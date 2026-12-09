"""
Colgate Anomaly Detection - Flask application (API + dashboard).

    python app/server.py                      # http://127.0.0.1:8050 (opens the browser)
    python app/server.py --port 9000 --no-browser

Endpoints
  GET  /                                   dashboard (single-page app)
  GET  /api/health
  GET  /api/knowledge                      phases, materials, CQAs, feature docs, model metrics, golden envelope, plain explanations
  GET  /api/samples                        bundled sample ZIPs
  POST /api/analyze        (multipart 'file' = ZIP/xlsx/csv, or repeated 'files' = loose CSV/Excel tables of one batch) -> {job}
  POST /api/identify       (multipart 'files') which MES export table each file is -> {files:[{name,role}], roles}
  POST /api/samples/<name>                 start an analysis job on a bundled sample -> {job}
  GET  /api/job/<id>                       job state: events (per-phase progress + timing) and the result when done
  GET  /api/history                        uploads + batch summaries; GET /api/history/stats; GET /api/history/<upload_id> full result
  DELETE /api/history/<upload_id>
  POST /api/history/<upload_id>/<batch_id>/actual   {"ph":..,"sg":..}  -> re-evaluates the stored upload with the actual values
  POST /api/history/<upload_id>/<batch_id>/calibration  {"use": true|false}
  GET  /api/calibration                    current plant-calibration state

Live database (read-only; the second way to get a batch in - see cdc_twin/livedb.py)
  GET  /api/live/status                    connection settings (no password), watcher state, the batches being watched
  POST /api/live/config  {config, password?, enable?}   save the settings (the password stays in memory only)
  POST /api/live/test    {config?, password?}           connect, check every table and its columns, list the newest batches
  POST /api/live/start | /api/live/stop | /api/live/check   watch the database / stop / check now
  POST /api/live/fetch   {batch_id}       read one batch from the database now and analyse it -> {job}
  POST /api/live/demo    {action: build | play | stop, minutes?}   demo database made from stored batches; play = a batch "running now"

Login (see cdc_twin/auth.py). Off until the first account exists; then every other /api call needs a login.
  GET  /api/auth/me                        {enabled, user, can_setup}
  POST /api/auth/setup   {name, password, display?}   the first (admin) account - only from the server computer itself
  POST /api/auth/login   {name, password, remember?}  /  POST /api/auth/logout
  POST /api/auth/password {old, new}       change one's own password
  GET|POST /api/auth/users, POST|DELETE /api/auth/users/<name>   accounts (admin only)

AI chat (see cdc_twin/assistant.py, cdc_twin/chatfiles.py) - Claude with read-only tools over the stored batches
  GET  /api/chat/status                    is the AI set up (API key), can this person set the key
  POST /api/chat/key     {key}             keep an API key in memory (admin; or the server computer when login is off)
  POST /api/chat/upload  (multipart 'files')   read files for the chat -> [{id, name, kind, note | error}]
  POST /api/chat/send    {chat_id?, message, files:[id], context?}  -> streamed lines of JSON: chat, text, tool, think, note, error, done
"""
from __future__ import annotations
import argparse, json, pathlib, sys, threading, time, uuid, webbrowser
from datetime import timedelta
from urllib.parse import urlparse
from flask import Flask, request, jsonify, send_from_directory, Response, session, g

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin.predict import Engine, knowledge_payload, to_json      # noqa: E402
from cdc_twin.ingest import discover_batch_sources, bundle_files, export_role, EXPORT_ROLES   # noqa: E402
from cdc_twin.history import History                                 # noqa: E402
from cdc_twin import calibration as calib                            # noqa: E402
from cdc_twin.explain import phase_explanations, MODEL_STEPS         # noqa: E402
from cdc_twin import livedb                                          # noqa: E402
from cdc_twin import auth                                            # noqa: E402
from cdc_twin import assistant as ai                                 # noqa: E402
from cdc_twin import chatfiles                                       # noqa: E402
from types import SimpleNamespace                                    # noqa: E402
from flask import stream_with_context                                # noqa: E402

STATIC = pathlib.Path(__file__).resolve().parent / "static"
SAMPLES = ROOT / "data" / "sample_upload"
SYNTHETIC_SAMPLES = {"sample_synthetic_complete.zip", "sample_in_progress_phase6.zip", "sample_in_progress_phase11.zip",
                     "sample_multi_batch.zip", "sample_bad_data.zip"}
app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024
# filled in once by create_app(), before the first request, so the handlers below use them directly
ENGINE: Engine = None  # type: ignore[assignment]
HIST: History = None  # type: ignore[assignment]
LIVE: livedb.LiveRunner = None  # type: ignore[assignment]
AUTH: auth.Users = None  # type: ignore[assignment]
CHAT: ai.Assistant = None  # type: ignore[assignment]
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
app.config.update(SESSION_COOKIE_NAME="cdc_session", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=30))

# ------------------------------------------------------------------------------------------------ login
OPEN_PATHS = {"/", "/api/health", "/api/auth/me", "/api/auth/login", "/api/auth/logout", "/api/auth/setup"}
ADMIN_ONLY = (("POST", "/api/live/config"), ("DELETE", "/api/history/"), ("*", "/api/auth/users"), ("POST", "/api/chat/key"))


def _local_request() -> bool:
    return request.remote_addr in ("127.0.0.1", "::1")


def _current_user():
    if not AUTH or not AUTH.enabled():
        return None
    name, sv = session.get("u"), session.get("sv")
    return AUTH.session_ok(name, sv) if name else None


@app.before_request
def login_guard():
    g.user = None
    if AUTH is None or not AUTH.enabled() or request.method == "OPTIONS":
        return None                                   # no account yet: the dashboard is open, as before
    if request.method not in ("GET", "HEAD") and not _same_origin():
        return _json({"ok": False, "error": "not allowed from another web site"}, 403)
    p = request.path
    if p in OPEN_PATHS or p.startswith("/static/"):
        return None
    g.user = _current_user()
    if not g.user:
        session.clear()
        return _json({"ok": False, "error": "Please log in.", "login": True}, 401)
    for method, prefix in ADMIN_ONLY:
        if (method == "*" or method == request.method) and p.startswith(prefix) and g.user.get("role") != "admin":
            return _json({"ok": False, "error": "Only an admin can do this."}, 403)
    return None


def _me(u=None):
    u = u or _current_user()
    return {"ok": True, "enabled": bool(AUTH and AUTH.enabled()),
            "user": {k: u.get(k) for k in ("name", "display", "role")} if u else None,
            "can_setup": bool(AUTH and not AUTH.enabled() and _local_request())}


def _start_session(u, remember: bool):
    session.clear()
    session["u"], session["sv"] = u["name"], u["sv"]
    session.permanent = bool(remember)


@app.get("/api/auth/me")
def auth_me():
    return _json(_me())


@app.post("/api/auth/setup")
def auth_setup():
    if not _same_origin():
        return _json({"ok": False, "error": "not allowed from another web site"}, 403)
    if AUTH.enabled():
        return _json({"ok": False, "error": "Login is already set up."}, 400)
    if not _local_request():
        return _json({"ok": False, "error": "The first account can only be made on the server computer itself."}, 403)
    b = request.get_json(silent=True) or {}
    try:
        AUTH.add(b.get("name") or "", b.get("password") or "", "admin", b.get("display") or "")
        u = AUTH.verify(b.get("name") or "", b.get("password") or "", request.remote_addr or "")
    except auth.AuthError as ex:
        return _json({"ok": False, "error": str(ex)}, 400)
    _start_session(u, True)
    return _json(_me(u))


@app.post("/api/auth/login")
def auth_login():
    if not AUTH.enabled():
        return _json({"ok": False, "error": "Login is not set up yet."}, 400)
    b = request.get_json(silent=True) or {}
    try:
        u = AUTH.verify(b.get("name") or "", b.get("password") or "", request.remote_addr or "")
    except auth.AuthError as ex:
        return _json({"ok": False, "error": str(ex)}, 401)
    _start_session(u, bool(b.get("remember")))
    return _json(_me(u))


@app.post("/api/auth/logout")
def auth_logout():
    session.clear()
    return _json(_me(None) | {"user": None})


@app.post("/api/auth/password")
def auth_password():
    b = request.get_json(silent=True) or {}
    u = g.user
    if not u:
        return _json({"ok": False, "error": "Login is not set up."}, 400)
    if not auth.check_password(b.get("old") or "", u["hash"]):
        return _json({"ok": False, "error": "The current password is not right."}, 400)
    try:
        AUTH.update(u["name"], password=b.get("new"))
    except auth.AuthError as ex:
        return _json({"ok": False, "error": str(ex)}, 400)
    _start_session(AUTH.get(u["name"]), session.permanent)     # this browser stays logged in, others are logged out
    return _json({"ok": True})


@app.get("/api/auth/users")
def auth_users():
    return _json({"ok": True, "users": AUTH.list()})


@app.post("/api/auth/users")
def auth_user_add():
    b = request.get_json(silent=True) or {}
    try:
        AUTH.add(b.get("name") or "", b.get("password") or "", b.get("role") or "user", b.get("display") or "")
    except auth.AuthError as ex:
        return _json({"ok": False, "error": str(ex)}, 400)
    return _json({"ok": True, "users": AUTH.list()})


# ------------------------------------------------------------------------------------------------ AI chat (cdc_twin/assistant.py)
def _chat_owner() -> str:
    u = g.get("user")
    return f"u:{u['name'].lower()}" if u else f"ip:{request.remote_addr}"


def _chat_foreign():
    """Another web site must never be able to make this server spend the AI key."""
    return None if _same_origin() else _json({"ok": False, "error": "not allowed from another web site"}, 403)


@app.get("/api/chat/status")
def chat_status():
    admin_or_local = (g.user.get("role") == "admin") if g.get("user") else (not AUTH.enabled() and _local_request())
    return _json({"ok": True, "sdk": CHAT.sdk_ok(), "configured": CHAT.configured(), "key_source": CHAT.key_source(),
                  "can_set_key": bool(admin_or_local), "model": ai.MODEL, "speech_to_text": chatfiles.whisper_ready(),
                  **CHAT.provider_info(str(request.args.get("batch") or "")[:20] or None)})   # the open batch: the local AI reads it ahead


@app.post("/api/chat/key")
def chat_key():
    bad = _chat_foreign()
    if bad:
        return bad
    if not AUTH.enabled() and not _local_request():
        return _json({"ok": False, "error": "The AI key can only be set on the server computer itself."}, 403)
    raw = str((request.get_json(silent=True) or {}).get("key") or "")
    # a key pasted from a .env line, with quotes or spaces: keep only the key itself
    key = raw.strip().split("=", 1)[-1].strip().strip("'\"").strip() if "ANTHROPIC_API_KEY" in raw else raw.strip().strip("'\"").strip()
    if key and not key.startswith("sk-ant-"):
        return _json({"ok": False, "error": "That is not an Anthropic API key (it starts with sk-ant-)."})
    prev = CHAT._key
    CHAT.set_key(key or None)
    if key:
        err = CHAT.check_key()
        if err:                                     # a refused key is an answer, not a server error: say why, keep the old one
            CHAT.set_key(prev)
            return _json({"ok": False, "error": err, **CHAT.provider_info()})
    return _json({"ok": True, "configured": CHAT.configured(), "key_source": CHAT.key_source(), **CHAT.provider_info()})


@app.post("/api/chat/upload")
def chat_upload():
    bad = _chat_foreign()
    if bad:
        return bad
    files = request.files.getlist("files")
    if not files:
        return _json({"ok": False, "error": "No file was sent."}, 400)
    out = [CHAT.add_file(_chat_owner(), pathlib.Path(f.filename or "file").name, f.read()) for f in files[:20]]
    return _json({"ok": True, "files": out})


@app.post("/api/chat/send")
def chat_send():
    bad = _chat_foreign()
    if bad:
        return bad
    b = request.get_json(silent=True) or {}
    text = str(b.get("message") or "")[:20000]
    files = [str(x) for x in (b.get("files") or [])][:20]
    if not text.strip() and not files:
        return _json({"ok": False, "error": "Type a question or add a file."}, 400)
    ctx = str(b.get("context") or "")[:600]
    owner = _chat_owner()
    open_batch = str(b.get("batch_id") or "")[:20] or None

    def gen():
        for ev in CHAT.turn(owner, b.get("chat_id"), text, files, ctx, open_batch):
            yield json.dumps(ev, ensure_ascii=False) + "\n"
    return Response(stream_with_context(gen()), mimetype="application/x-ndjson", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/api/auth/users/<name>", methods=["POST", "DELETE"])
def auth_user_change(name):
    b = request.get_json(silent=True) or {}
    try:
        if request.method == "DELETE":
            if name.lower() == g.user["name"].lower():
                raise auth.AuthError("You cannot remove your own account.")
            AUTH.remove(name)
        else:
            AUTH.update(name, password=b.get("password"), role=b.get("role"), display=b.get("display"))
    except auth.AuthError as ex:
        return _json({"ok": False, "error": str(ex)}, 400)
    return _json({"ok": True, "users": AUTH.list()})


@app.after_request
def add_cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Requested-With"
    return resp


@app.route("/api/<path:subpath>", methods=["OPTIONS"])
def api_options(subpath):
    return Response(status=204)


def _json(obj, status=200):
    return Response(to_json(obj), status=status, mimetype="application/json")


def refresh_calibration():
    ENGINE.calibration_rows = HIST.calibration_rows()


def _safe_record(cb, res, name, file_bytes, **kw):
    """Store a finished analysis in History. A storage problem (locked / out-of-date database file) must never
    discard the analysis itself: log it, tell the client through the job events and return None."""
    try:
        return HIST.record(res, name, file_bytes, **kw)
    except Exception as ex:   # noqa
        import traceback; traceback.print_exc()
        res.setdefault("validation", {}).setdefault("issues", []).append(
            {"severity": "warning", "code": "history_not_saved",
             "message": f"Result could not be saved to History ({type(ex).__name__}: {ex}). Restart the server and re-upload."})
        cb({"stage": "validate", "message": f"History not saved: {type(ex).__name__}: {ex}", "t": 0})
        return None


# ------------------------------------------------------------------------------------------------ pages
@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/api/health")
def health():
    return jsonify(ok=True, models=ENGINE.models is not None, envelope=ENGINE.env is not None,
                   model_summary=ENGINE.models.summary if ENGINE.models else None, history=HIST.stats(),
                   calibration=calib.compute(ENGINE.calibration_rows))


@app.get("/api/knowledge")
def knowledge():
    kb = knowledge_payload(ENGINE)
    kb["explanations"] = phase_explanations()
    kb["model_steps"] = [{"title": t, "text": x, "icon": i} for t, x, i in MODEL_STEPS]
    kb["calibration"] = calib.compute(ENGINE.calibration_rows)
    return _json(kb)


@app.get("/api/samples")
def samples():
    return jsonify([{"name": p.name, "synthetic": p.name in SYNTHETIC_SAMPLES, "size": p.stat().st_size} for p in sorted(SAMPLES.glob("*.zip"))])


# ------------------------------------------------------------------------------------------------ jobs
def _typed_actuals(uid):
    """Lab values a person typed for a live batch must survive the next live check of that batch."""
    old = HIST.get_result(uid) if uid else None
    out = {}
    for bid, b in ((old or {}).get("batches") or {}).items():
        a = b.get("actual") or {}
        if a.get("source") == "entered by user" and (a.get("ph") is not None or a.get("sg") is not None):
            out[bid] = {"ph": a.get("ph"), "sg": a.get("sg")}
    return out or None


def _start_job(data: bytes, name: str, source: str, upload_id: str | None = None, label: str | None = None):
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "state": "running", "events": [], "started": time.time(), "filename": name, "result": None, "error": None}

    def cb(e):
        e = dict(e); e["ts"] = time.time()
        JOBS[jid]["events"].append(e)

    def run():
        t0 = time.time()
        try:
            try:
                sources = discover_batch_sources(data, name)
            except Exception:
                sources = [{"name": name, "filename": name, "data": data, "type": "file"}]

            synthetic = source == "sample" and name in SYNTHETIC_SAMPLES
            data_label = label or ("synthetic sample" if synthetic else ("real reference" if name == "sample_real_batch_04267.zip" else "upload"))

            if len(sources) <= 1:
                # Single-batch processing (preserves original behavior)
                src = sources[0] if sources else None
                b_data = src["data"] if src else data
                b_name = src["filename"] if src else name
                is_zip = b_name.lower().endswith(".zip") or (isinstance(b_data, bytes) and len(b_data) >= 4 and b_data[:4] == b"PK\x03\x04")
                path = b_data if is_zip else _tmp(b_data, b_name)
                try:
                    res = ENGINE.analyze_upload(path, b_name, _typed_actuals(upload_id), progress=cb)
                finally:
                    if isinstance(path, pathlib.Path) and path.exists():
                        try: path.unlink(missing_ok=True)
                        except Exception: pass

                if upload_id:      # a live batch keeps one history entry that is updated in place
                    res["upload_id"] = upload_id
                uid = _safe_record(cb, res, b_name, b_data if isinstance(b_data, bytes) else data, source=source,
                                   data_label=data_label, use_for_calibration=not synthetic and not (source == "live" and _live_demo()))
                res["upload_id"] = uid
                if res.get("ok") and uid:
                    refresh_calibration()
                JOBS[jid]["result"] = res
                JOBS[jid]["state"] = "done"
            else:
                # Bulk multi-batch processing (100, 200, up to 1,000 batches)
                total_n = len(sources)
                cb({"stage": "bulk_start", "total_batches": total_n,
                    "message": f"Extracted {total_n} batch files from {name}. Processing sequentially...", "t": 0})

                bulk_res = {
                    "ok": True,
                    "filename": name,
                    "total_batches": total_n,
                    "batches": {},
                    "batch_ids": [],
                    "validation": {"files": [], "issues": []},
                    "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "model_summary": ENGINE.models.summary if ENGINE.models else None,
                    "data_mode": f"bulk upload ({total_n} batches processed sequentially)"
                }

                for idx, src in enumerate(sources, 1):
                    s_name = src["filename"]
                    s_data = src["data"]
                    is_zip = s_name.lower().endswith(".zip") or (isinstance(s_data, bytes) and len(s_data) >= 4 and s_data[:4] == b"PK\x03\x04")
                    s_path = s_data if is_zip else _tmp(s_data, s_name)

                    cb({"stage": "batch_start", "batch_idx": idx, "total_batches": total_n, "filename": s_name,
                        "message": f"[{idx}/{total_n}] Processing {s_name}...", "t": time.time() - t0})

                    def sub_cb(e):
                        ev = dict(e)
                        ev["batch_idx"] = idx
                        ev["total_batches"] = total_n
                        ev["current_file"] = s_name
                        cb(ev)

                    try:
                        single_res = ENGINE._analyze_single_upload(s_path, s_name, None, progress=sub_cb, t0=t0)
                    finally:
                        if isinstance(s_path, pathlib.Path) and s_path.exists():
                            try: s_path.unlink(missing_ok=True)
                            except Exception: pass

                    if single_res.get("ok"):
                        s_bytes = s_data if isinstance(s_data, bytes) else None
                        batch_label = f"bulk ({name})" if source != "sample" else "sample"
                        # Record each batch separately in History so every batch has its own standalone entry
                        sub_uid = _safe_record(cb, single_res, s_name, s_bytes, source=source, data_label=batch_label,
                                               use_for_calibration=not synthetic)
                        single_res["upload_id"] = sub_uid
                        if sub_uid:
                            refresh_calibration()     # the batch just stored becomes plant history for the next ones

                        for bid, b in single_res.get("batches", {}).items():
                            b["upload_id"] = sub_uid
                            bulk_res["batches"][bid] = b
                            bulk_res["batch_ids"].append(bid)
                            cb({
                                "stage": "batch_done",
                                "batch_idx": idx,
                                "total_batches": total_n,
                                "batch_id": bid,
                                "upload_id": sub_uid,
                                "filename": s_name,
                                "pred_ph": (b.get("prediction", {}).get("ph") or {}).get("value"),
                                "pred_sg": (b.get("prediction", {}).get("sg") or {}).get("value"),
                                "anomalies": (b.get("anomaly_summary") or {}).get("n") or 0,
                                "current_phase": b.get("current_phase"),
                                "message": f"[{idx}/{total_n}] Completed batch {bid} ({s_name})",
                                "t": time.time() - t0
                            })

                        bulk_res["validation"]["files"].extend(single_res.get("validation", {}).get("files", []))
                        bulk_res["validation"]["issues"].extend(single_res.get("validation", {}).get("issues", []))
                    else:
                        cb({"stage": "error", "batch_idx": idx, "filename": s_name,
                            "message": f"[{idx}/{total_n}] Error in {s_name}: {single_res.get('error')}", "t": time.time() - t0})

                bulk_res["elapsed_s"] = round(time.time() - t0, 2)
                if bulk_res["batches"]:
                    refresh_calibration()
                    bulk_res["upload_id"] = next((b.get("upload_id") for b in bulk_res["batches"].values() if b.get("upload_id")), None)

                cb({"stage": "done", "total_batches": len(bulk_res["batch_ids"]),
                    "message": f"Bulk analysis of {len(bulk_res['batch_ids'])} batches complete in {bulk_res['elapsed_s']} s", "t": time.time() - t0})

                JOBS[jid]["result"] = bulk_res
                JOBS[jid]["state"] = "done"

        except Exception as ex:   # noqa
            import traceback; traceback.print_exc()
            JOBS[jid]["state"] = "error"; JOBS[jid]["error"] = f"{type(ex).__name__}: {ex}"
        JOBS[jid]["finished"] = time.time()
        # keep the job table small
        with LOCK:
            if len(JOBS) > 30:
                for k in sorted(JOBS, key=lambda k: JOBS[k]["started"])[:-30]:
                    JOBS.pop(k, None)

    threading.Thread(target=run, daemon=True).start()
    return jid


def _tmp(data: bytes, name: str) -> pathlib.Path:
    d = ROOT / "data" / "_uploads"; d.mkdir(exist_ok=True)
    p = d / f"{uuid.uuid4().hex[:8]}_{pathlib.Path(name).name}"
    p.write_bytes(data)
    return p


ALLOWED_UPLOAD = (".zip", ".xlsx", ".xlsm", ".xls", ".csv")


@app.post("/api/analyze")
def analyze():
    """Accepts either one file (field 'file': a ZIP, an xlsx or a csv) or several loose export tables (field 'files',
    repeated): the CSV / Excel tables of one batch. Loose files are bundled into one in-memory ZIP so the
    rest of the pipeline (discovery, validation, phase mapping, prediction, history) is exactly the same."""
    files = [f for f in request.files.getlist("files") if f and f.filename] or [f for f in [request.files.get("file")] if f and f.filename]
    if not files:
        return _json({"ok": False, "error": "no file in the upload"}, 400)
    bad = [pathlib.Path(f.filename or "").name for f in files if not (f.filename or "").lower().endswith(ALLOWED_UPLOAD)]
    if bad:
        return _json({"ok": False, "error": f"unsupported file type: {', '.join(bad)} — upload .csv, .xlsx or a .zip"}, 400)
    if len(files) == 1:
        f = files[0]
        return jsonify(job=_start_job(f.read(), pathlib.Path(f.filename or "upload.zip").name, "upload"))
    zips = [pathlib.Path(f.filename or "").name for f in files if (f.filename or "").lower().endswith(".zip")]
    if zips:
        return _json({"ok": False, "error": "upload one ZIP on its own, or several CSV / Excel tables together — not both"}, 400)
    loose = [(pathlib.Path(f.filename or "").name, f.read()) for f in files]
    hint = (request.form.get("batch") or "").strip() or None
    data, name = bundle_files(loose, hint)
    roles = {n: export_role(n, raw) for n, raw in loose}
    return jsonify(job=_start_job(data, name, "upload"), bundled=name, roles=roles)


@app.post("/api/identify")
def identify():
    """Tell the client what each selected file is (MES export table role) before it commits to an upload."""
    out = []
    for f in request.files.getlist("files"):
        raw = f.read()
        out.append({"name": pathlib.Path(f.filename or "").name, "size": len(raw), "role": export_role(f.filename or "", raw)})
    return jsonify(files=out, roles={k: {"title": v[0], "export": v[1], "note": v[2]} for k, v in EXPORT_ROLES.items()})


@app.post("/api/samples/<name>")
def analyze_sample(name):
    p = SAMPLES / pathlib.Path(name).name
    if not p.exists():
        return _json({"ok": False, "error": "unknown sample"}, 404)
    return jsonify(job=_start_job(p.read_bytes(), p.name, "sample"))


@app.get("/api/job/<jid>")
def job(jid):
    j = JOBS.get(jid)
    if not j:
        return _json({"ok": False, "error": "unknown job"}, 404)
    since = request.args.get("since", type=int, default=0)
    out = {"id": jid, "state": j["state"], "events": j["events"][since:], "n_events": len(j["events"]),
           "elapsed_s": round((j.get("finished") or time.time()) - j["started"], 2), "error": j["error"]}
    if j["state"] == "done" and request.args.get("result", "1") == "1":
        out["result"] = j["result"]
    return _json(out)


# ------------------------------------------------------------------------------------------------ history
@app.get("/api/history")
def history():
    return _json({"uploads": HIST.list_uploads(2500), "stats": HIST.stats(), "calibration": calib.compute(ENGINE.calibration_rows)})


@app.get("/api/history/stats")
def history_stats():
    return _json(HIST.stats())


@app.get("/api/history/<uid>")
def history_item(uid):
    r = HIST.get_result(uid)
    if not r:
        return _json({"ok": False, "error": "unknown upload"}, 404)
    return _json(r)

@app.delete("/api/history/<uid>")
def history_delete(uid):
    HIST.delete(uid); refresh_calibration()
    return jsonify(ok=True)


@app.post("/api/history/<uid>/<bid>/actual")
def history_actual(uid, bid):
    body = request.get_json(force=True) or {}
    name, data = HIST.get_file(uid)
    if data is None or name is None:
        return _json({"ok": False, "error": "the original file of this upload is not stored"}, 404)
    vals = {k: (float(body[k]) if body.get(k) not in (None, "") else None) for k in ("ph", "sg")}
    old = HIST.get_result(uid) or {}
    actuals = {b: {"ph": (old.get("batches", {}).get(b, {}).get("actual") or {}).get("ph"),
                   "sg": (old.get("batches", {}).get(b, {}).get("actual") or {}).get("sg")} for b in old.get("batch_ids", [])}
    actuals[bid] = vals
    # the batch must not calibrate itself: exclude it while re-evaluating
    ENGINE.calibration_rows = [r for r in HIST.calibration_rows() if r["batch_id"] != bid]
    res = ENGINE.analyze_upload(data if name.lower().endswith(".zip") else _tmp(data, name), name, actuals)
    res["upload_id"] = uid
    src = next((u["source"] for u in HIST.list_uploads(500) if u["id"] == uid), "upload")
    HIST.record(res, name, data, source=src, use_for_calibration=(src != "sample" or name not in SYNTHETIC_SAMPLES))
    refresh_calibration()
    return _json(res)


@app.post("/api/history/<uid>/<bid>/calibration")
def history_cal_flag(uid, bid):
    body = request.get_json(force=True) or {}
    HIST.set_calibration_flag(uid, bid, bool(body.get("use", True))); refresh_calibration()
    return _json({"ok": True, "calibration": calib.compute(ENGINE.calibration_rows)})


@app.get("/api/calibration")
def calibration_state():
    return _json({"calibration": calib.compute(ENGINE.calibration_rows), "rows": ENGINE.calibration_rows})


# ------------------------------------------------------------------------------------------------ live database
def _live_analyze(data: bytes, name: str, upload_id: str, label: str) -> dict:
    """Called by the watcher for every batch whose tables changed: the normal analysis, stored under one history id."""
    res = ENGINE.analyze_upload(data, name, _typed_actuals(upload_id))
    res["upload_id"] = upload_id
    stored = _safe_record(lambda e: None, res, name, data, source="live", data_label=label, use_for_calibration=not _live_demo())
    res["upload_id"] = stored
    if res.get("ok") and stored:
        refresh_calibration()
    return res


def _live_demo() -> bool:
    """Demo batches are copies of stored batches: their lab results must not count twice in the plant calibration."""
    return bool(LIVE and LIVE.cfg.get("kind") == "sqlite")


def _same_origin() -> bool:
    """The live endpoints can reach the plant database with this computer's sign-in, so only the dashboard itself may
    call them: a request sent by another web site (it carries a foreign Origin header) is refused."""
    o = request.headers.get("Origin")
    return not o or urlparse(o).netloc == request.host


def _live_body():
    body = request.get_json(silent=True) or {}
    pw = body.pop("password", None) or None
    return body, pw


@app.get("/api/live/status")
def live_status():
    if not _same_origin():
        return _json({"ok": False, "error": "not allowed from another web site"}, 403)
    return _json(LIVE.status())


@app.post("/api/live/config")
def live_config():
    if not _same_origin():
        return _json({"ok": False, "error": "not allowed from another web site"}, 403)
    body, pw = _live_body()
    try:
        LIVE.set_config(body.get("config") or {}, password=pw)
        if body.get("enable") is not None:
            LIVE.set_enabled(bool(body["enable"]))
    except livedb.LiveError as ex:
        return _json({"ok": False, "error": str(ex)}, 400)
    return _json({"ok": True, "status": LIVE.status()})


@app.post("/api/live/test")
def live_test():
    if not _same_origin():
        return _json({"ok": False, "error": "not allowed from another web site"}, 403)
    body, pw = _live_body()
    try:
        return _json(LIVE.test(body.get("config"), pw))
    except livedb.LiveError as ex:
        return _json({"ok": False, "connected": False, "message": str(ex), "tables": {}, "recent": []})


@app.post("/api/live/<action>")
def live_action(action):
    if not _same_origin():
        return _json({"ok": False, "error": "not allowed from another web site"}, 403)
    body, _ = _live_body()
    try:
        if action == "start":
            if not livedb.configured(LIVE.cfg):
                return _json({"ok": False, "error": "Enter and save the connection settings first."}, 400)
            LIVE.set_enabled(True)
        elif action == "stop":            # Live off: nothing live keeps running, the demo batch stops too
            LIVE.set_enabled(False)
            if LIVE.demo and LIVE.demo.alive():
                LIVE.demo.stop()
        elif action == "check":
            LIVE.poll_soon()
        elif action == "fetch":
            data, name, uid, label = LIVE.fetch(str(body.get("batch_id") or "").strip() or None, body.get("log_id"))
            return _json({"ok": True, "job": _start_job(data, name, "live", upload_id=uid, label=label)})
        elif action == "demo":
            what = body.get("action")
            path = ROOT / livedb.DEFAULTS["path"]
            if what == "build":
                if LIVE.demo and LIVE.demo.alive() and LIVE.demo.thread:
                    LIVE.demo.stop(); LIVE.demo.thread.join(5)
                out = livedb.build_demo(HIST, path, int(body.get("n") or 6))
                return _json({**out, "status": LIVE.status()})
            if what == "play":
                if not path.exists():
                    livedb.build_demo(HIST, path, 6)
                if LIVE.demo and LIVE.demo.alive() and LIVE.demo.thread:
                    LIVE.demo.stop(); LIVE.demo.thread.join(5)
                LIVE.demo = livedb.DemoPlayer(path, body.get("log_id"), float(body.get("minutes") or 4)).start()
                for _ in range(50):        # the page follows the demo batch: wait until its number is known
                    if LIVE.demo.batch_id or not LIVE.demo.alive():
                        break
                    time.sleep(0.1)
                LIVE.poll_soon()
            elif what == "stop":
                if LIVE.demo:
                    LIVE.demo.stop()
            else:
                return _json({"ok": False, "error": "unknown demo action"}, 400)
        else:
            return _json({"ok": False, "error": "unknown action"}, 404)
    except livedb.LiveError as ex:
        return _json({"ok": False, "error": str(ex)}, 400)
    return _json({"ok": True, "status": LIVE.status()})


# ------------------------------------------------------------------------------------------------ startup
def seed_reference(hist: History, engine: Engine):
    """Analyse the real reference batch 04267 once so the History and the calibration start with real plant data."""
    have = {b["batch_id"] for u in hist.list_uploads(500) for b in u["batches"] if u["source"] == "reference"}
    if "04267" not in have:
        p = SAMPLES / "sample_real_batch_04267.zip"
        if p.exists():
            res = engine.analyze_upload(p.read_bytes(), p.name)
            hist.record(res, p.name, p.read_bytes(), source="reference", data_label="real reference batch (attachments)",
                        note="Batch 04267, Train INOCM3, Lot 6219IN083C - the complete real batch from CDC_PHASE_BREAKDOWN.xlsx")
    if "04380" not in have:
        # materials-only reference batch 04380 (Colgate Report): no step timeline, so no model prediction; the documented
        # pH prior (silicate 51.84 kg -> 9.637) stands in as 'raw prediction' for calibration, clearly labelled.
        from cdc_twin.physics import ph_prior, rho_ideal_from_masses
        prior = ph_prior(51.84, 26.3)["ph"]
        rho, _ = rho_ideal_from_masses({"na_silicate": 51.84, "pcc": 1092.0, "rncc": 1221.0}, True)
        fake = {"ok": True, "filename": "Colgate_Report_batch_04380 (materials only)", "batch_ids": ["04380"], "validation": {"files": [], "issues": []},
                "batches": {"04380": {"ok": True, "batch_id": "04380", "current_phase": 14, "progress_pct": 100.0,
                                      "status": {"complete": True, "phases": []},
                                      "prediction": {"ph": {"value": prior, "lo": None, "hi": None, "raw": {"value": prior}, "model": "physics prior (no timeline)"},
                                                     "sg": {"value": None, "lo": None, "hi": None, "raw": {"value": None}, "model": None}},
                                      "actual": {"ph": 9.65, "sg": 1.62, "source": "[CRIT] Phase-14 / [GB] Colgate Report (12-Aug-26)"},
                                      "anomaly_summary": {"status": "normal", "by_severity": {"critical": 0, "warning": 0, "info": 0}, "n": 0},
                                      "reliability": {"level": "reference", "reason": "materials-only reference, no step timeline"},
                                      "materials_only": True}},
                "elapsed_s": 0.0}
        hist.record(fake, "Colgate_Report_batch_04380.xlsx", None, source="reference", data_label="real reference batch (materials only)",
                    note="Batch 04380 (12-Aug-26): material actuals from Golden_Batch_Data.xlsx 'Colgate Report'; pH 9.65 / SG 1.62 from the Criticality workbook")


def create_app(models_dir=None, db_path=None, seed=True, live_config=None):
    global ENGINE, HIST, LIVE, AUTH, CHAT
    HIST = History(db_path or ROOT / "data" / "history.db")
    # accounts and the cookie-signing key sit next to the history database too (never in the project code)
    base = pathlib.Path(db_path or ROOT / "data" / "history.db")
    AUTH = auth.Users(base.with_name("users.json"))
    app.secret_key = auth.secret_key(base.with_name("session.key"))
    ENGINE = Engine(models_dir or ROOT / "models")
    if seed and ENGINE.models is not None:
        seed_reference(HIST, ENGINE)
    refresh_calibration()
    # the live settings sit next to the history database (no password in that file)
    LIVE = livedb.LiveRunner(live_config or pathlib.Path(db_path or ROOT / "data" / "history.db").with_name("live_db.json"), _live_analyze, root=ROOT)
    # the AI chat reads the same stored results through read-only tools
    kb = knowledge_payload(ENGINE)
    CHAT = ai.Assistant(SimpleNamespace(hist=HIST, engine=ENGINE, live=LIVE, auth=AUTH, calib=calib, kb=kb, kb_phases=kb.get("phases") or [],
                                        explanations=phase_explanations(), model_steps=MODEL_STEPS), ROOT)
    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--models", default=str(ROOT / "models"))
    ap.add_argument("--db", default=str(ROOT / "data" / "history.db"))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    # Windows lets several processes bind the same port; an older server left running would then keep answering
    # some requests with out-of-date code. Refuse to start while something already serves this port.
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((a.host, a.port)) == 0:
            print(f"\n  ERROR: something is already listening on http://{a.host}:{a.port} (an earlier Colgate Anomaly Detection?).\n"
                  f"  Stop it first (close its terminal window / Ctrl+C) or start this one with  --port {a.port + 1}\n")
            sys.exit(2)
    create_app(a.models, a.db)
    if ENGINE.models is None:
        print("WARNING: no trained models in", a.models, "- run  python scripts/train.py  first (predictions unavailable)")
    LIVE.start()
    CHAT.provider_info()            # with the local AI: load the model now so the first question is answered sooner
    url = f"http://{a.host}:{a.port}"
    print(f"\n  Colgate Anomaly Detection running at {url}   (Ctrl+C to stop)")
    if LIVE.cfg["enabled"]:
        print(f"  Live database: watching {livedb.describe(LIVE.cfg)} every {LIVE.cfg['poll_seconds']} s")
    print()
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host=a.host, port=a.port, debug=a.debug, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()

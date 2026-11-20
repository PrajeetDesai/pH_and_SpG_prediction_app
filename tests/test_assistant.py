"""AI chat tests without an API key: the website rules ported to the server, tool input checks, file reading,
the refusal-fallback echo rule and the chat endpoints' guards (pytest -q tests/)."""
import io, json, pathlib, sys, zipfile
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "app"))
from cdc_twin import assistant as ai, chatfiles   # noqa: E402


def _batch(complete=True, ph=9.6, sg=1.62, lab_ph=None, q=0, t=0, watch=0):
    return {"ok": True, "status": {"complete": complete}, "current_phase": 14 if complete else 9,
            "prediction": {"ph": {"value": ph}, "sg": {"value": sg}}, "actual": {"ph": lab_ph, "sg": None},
            "tt": {"summary": {"quality": {"n_anomaly": q, "n_watch": watch, "n_rows": 10}, "time": {"n_anomaly": t, "n_watch": 0, "n_rows": 5}},
                   "has": {"quality": True, "time": True}}, "anomalies": []}


def test_verdict_and_score_follow_the_website_rules():
    assert ai.verdict(_batch())["title"] == "Success"
    assert ai.verdict(_batch(complete=False))["title"] == "In progress"
    assert ai.verdict(_batch(q=1))["title"] == "Fail"                                  # a quality anomaly fails the batch
    assert ai.verdict(_batch(t=3))["title"] == "Success"                               # time anomalies do not
    v = ai.verdict(_batch(ph=9.5, lab_ph=10.4))                                        # the lab value wins over the prediction
    assert v["title"] == "Fail" and v["ph"]["from"] == "lab" and v["ph"]["inside_allowed_range"] is False
    s = ai.batch_score(_batch(q=2, t=6, watch=3), ai.verdict(_batch(q=2, t=6, watch=3)))
    assert s["score"] == 100 - 20 - 20 - 3 and s["stars"] == 1                       # 57: one star (two stars from 60)


def test_tool_inputs_are_checked():
    T = ai.Tools(SimpleNamespace())
    for name, args in [("get_batch", {}), ("get_step", {"step": "x"}), ("get_anomalies", {"batch_id": "1", "kind": "other"}),
                       ("list_batches", {"with_lab_result": "yes"}), ("nope", {})]:
        try:
            T.run(name, args); assert False, name
        except ValueError:
            pass
    assert all(t["eager_input_streaming"] and t["input_schema"]["additionalProperties"] is False for t in ai.TOOLS)


def test_echo_drops_thinking_and_tool_use_before_a_fallback_switch():
    B = lambda t, **k: SimpleNamespace(type=t, **k)
    content = [B("thinking"), B("tool_use", id="a"), B("text", text="partial"), B("fallback"), B("thinking"), B("tool_use", id="b"), B("text", text="x")]
    kept = [b.type for b in ai.Assistant._echo(content)]
    assert kept == ["text", "fallback", "thinking", "tool_use", "text"]
    assert ai.Assistant._echo([B("text"), B("tool_use", id="c")]) == ai.Assistant._echo([B("text"), B("tool_use", id="c")])


def test_files_are_read_or_refused_with_a_reason(tmp_path):
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (9000, 200)).save(b, "PNG")
    r = chatfiles.convert("wide.png", b.getvalue(), tmp_path)
    assert r["kind"] == "image" and "scaled down" in r["note"] and r["blocks"][1]["source"]["media_type"] in ("image/png", "image/jpeg")
    dx = io.BytesIO()
    with zipfile.ZipFile(dx, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>pH was 9.60</w:t></w:r></w:p></w:body></w:document>')
    assert "pH was 9.60" in chatfiles.convert("n.docx", dx.getvalue(), tmp_path)["blocks"][0]["text"]
    big = ("x" * 100 + "\n") * 5000
    r = chatfiles.convert("big.txt", big.encode(), tmp_path)
    assert "only the first" in r["note"] and "[NOTE: this file was cut" in r["blocks"][0]["text"]   # never cut silently
    pdf = chatfiles.convert("a.pdf", b"%PDF-1.4\n<</Type /Page>>\n%%EOF", tmp_path)
    assert pdf["blocks"][1]["type"] == "document" and pdf["blocks"][1]["source"]["media_type"] == "application/pdf"
    for name, data in [("x.exe", b"MZ\0\0\x90\0binary\0"), ("old.doc", b"\xd0\xcf\x11\xe0"), ("e.txt", b"")]:
        try:
            chatfiles.convert(name, data, tmp_path); assert False, name
        except chatfiles.FileError:
            pass


def test_chat_endpoints_guard(tmp_path):
    import server
    app = server.create_app(ROOT / "models", tmp_path / "h.db", seed=False)
    c = app.test_client()
    st = c.get("/api/chat/status").get_json()
    assert st["ok"] and st["model"] == ai.MODEL and "can_set_key" in st
    J = {"Content-Type": "application/json"}
    server.CHAT.configured = lambda: False
    import os
    os.environ["LLM_PROVIDER"] = "offline"
    try:
        def ask(q):
            evs = [json.loads(l) for l in c.post("/api/chat/send", data=json.dumps({"message": q}), headers=J).data.decode().splitlines() if l.strip()]
            return evs, "".join(e.get("d", "") for e in evs if e["t"] == "text")
        evs, txt = ask("pH ane SG nu allowed range shu che?")                          # fixed question: answered by code
        assert any(e["t"] == "source" for e in evs) and "9.00" in txt and "1.65" in txt
        evs, txt = ask("batch 123 result")
        assert "No stored batch 123" in txt                                           # says so instead of guessing
        evs, txt = ask("Who is the plant manager?")                                   # free-form without a model: says what it can do
        assert not any(e["t"] == "source" for e in evs) and "I need an AI" in txt
        evs, txt = ask("kem cho")                                                    # greetings: instant English reply by code
        assert txt.startswith("Hello!")
        assert "Time anomaly" in ask("what is a time anomaly?")[1] and "1.58" in ask("SG etle shu?")[1]   # the dashboard's words: by code
        assert "I need an AI" in ask("what is the failure rate?")[1]                 # not a definition: goes to the AI
        from cdc_twin import chatlocal as L
        assert not L.about_plant("What is time?") and L.about_plant("why did batch 3815 fail") and L.about_plant("which batches failed")
        assert c.get("/api/chat/status").get_json()["provider"] == "offline"
    finally:
        os.environ.pop("LLM_PROVIDER", None)
    assert c.post("/api/chat/send", data=json.dumps({"message": "hi"}), headers={**J, "Origin": "http://evil.example"}).status_code == 403
    assert c.post("/api/chat/key", data=json.dumps({"key": "k"}), headers=J, environ_base={"REMOTE_ADDR": "10.0.0.9"}).status_code == 403
    r = c.post("/api/chat/key", data=json.dumps({"key": "hello"}), headers=J)
    assert r.status_code == 200 and r.get_json()["ok"] is False and "sk-ant-" in r.get_json()["error"]   # a wrong key is explained, no 400
    r = c.post("/api/chat/upload", data={"files": (io.BytesIO(b"a,b\n1,2\n"), "t.csv")}, content_type="multipart/form-data").get_json()
    assert r["files"][0]["ok"] and r["files"][0]["kind"] == "text"

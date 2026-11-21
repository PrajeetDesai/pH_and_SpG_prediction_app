"""
Chat answers that need no cloud AI.

* FixedAnswers - the common questions (batch result, failed batches, pH/SG range, anomalies, step info) are answered
  by code straight from the stored results: exact numbers, the same rules as the website, no model involved.
* Ollama - free-form questions can go to a small local model (Ollama on this computer, default llama3.2:3b). It gets only
  the data that the question needs, picked here by code, and must say "This is not in the data." otherwise.

Settings (environment): LLM_PROVIDER = auto | anthropic | ollama | offline (auto: Anthropic when a key is set, else
Ollama when it runs with the model, else offline = fixed answers only), OLLAMA_MODEL (default llama3.2:3b), OLLAMA_HOST.
"""
from __future__ import annotations
import json, os, re, time, urllib.error, urllib.request
from datetime import datetime

OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
if not OLLAMA_URL.startswith("http"):
    OLLAMA_URL = "http://" + OLLAMA_URL
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b").strip()   # qwen3:4b wrote its reasoning into the answer here
NOT_IN_DATA = "This is not in the data."


def provider_setting() -> str:
    v = os.environ.get("LLM_PROVIDER", "auto").strip().lower()
    return v if v in ("auto", "anthropic", "ollama", "offline") else "auto"


def _is_cloud(name: str) -> bool:      # Ollama "-cloud" models run on someone else's servers: never used here
    return "cloud" in name.lower().split(":")[-1] or name.lower().endswith("-cloud")


_ease = {"until": 0.0, "thread": None}


def _lower_ai_priority():
    """Ollama starts its engine (llama-server.exe) at "above normal" priority on Windows. On this 4-core PC with no graphics card
    that froze the browser while the AI worked (1 frame a second: the chat's close button, the page swipe and every click waited).
    At "below normal" the screen comes first and the AI still gets all the CPU time that is left."""
    import ctypes
    from ctypes import wintypes as W

    class PE(ctypes.Structure):     # PROCESSENTRY32W
        _fields_ = [("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD), ("heap", ctypes.c_size_t), ("module", W.DWORD),
                    ("threads", W.DWORD), ("parent", W.DWORD), ("base", ctypes.c_long), ("flags", W.DWORD), ("exe", ctypes.c_wchar * 260)]
    k = ctypes.WinDLL("kernel32")
    k.CreateToolhelp32Snapshot.restype = k.OpenProcess.restype = W.HANDLE
    k.OpenProcess.argtypes = (W.DWORD, W.BOOL, W.DWORD)
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = (W.HANDLE, ctypes.POINTER(PE))
    k.GetPriorityClass.argtypes = k.CloseHandle.argtypes = (W.HANDLE,)
    k.SetPriorityClass.argtypes = (W.HANDLE, W.DWORD)
    snap = k.CreateToolhelp32Snapshot(2, 0)                     # all processes
    if not snap or snap == W.HANDLE(-1).value:
        return
    try:
        e = PE(); e.size = ctypes.sizeof(PE); ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            exe = e.exe.lower()
            if exe in ("llama-server.exe", "ollama_llama_server.exe", "ollama.exe"):
                h = k.OpenProcess(0x1000 | 0x0200, False, e.pid)     # read and set the priority
                if h:
                    try:
                        c = k.GetPriorityClass(h)             # 0x8000 above normal, 0x80 high, 0x20 normal
                        if c == 0x8000 or (exe != "ollama.exe" and c in (0x80, 0x20)):   # ollama.exe at normal = the server itself
                            k.SetPriorityClass(h, 0x4000)     # below normal
                    finally:
                        k.CloseHandle(h)
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)


def ease_cpu(seconds: float = 90):
    """Keep the AI engine below normal priority while it works: checked every 3 s for the next `seconds` (a request can
    start a new engine process). Windows only; the setting OLLAMA_PRIORITY=keep turns this off."""
    if os.name != "nt" or os.environ.get("OLLAMA_PRIORITY", "").strip().lower() == "keep":
        return
    _ease["until"] = max(_ease["until"], time.time() + seconds)
    t = _ease["thread"]
    if t is not None and t.is_alive():
        return

    def run():
        while time.time() < _ease["until"]:
            try:
                _lower_ai_priority()
            except Exception:   # noqa - never let this disturb an answer
                pass
            time.sleep(3)
    import threading
    _ease["thread"] = threading.Thread(target=run, daemon=True, name="ai-priority")
    _ease["thread"].start()


_oll = {"t": 0.0}


def ollama_status(force: bool = False) -> dict:
    if not force and time.time() - _oll["t"] < 15:
        return dict(_oll)
    st = {"t": time.time(), "running": False, "has_model": False, "model": OLLAMA_MODEL, "cloud_refused": _is_cloud(OLLAMA_MODEL)}
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=2) as r:
            names = [m.get("name", "") for m in json.load(r).get("models", [])]
        want = OLLAMA_MODEL if ":" in OLLAMA_MODEL else OLLAMA_MODEL + ":latest"
        st.update(running=True, has_model=(want in names) and not st["cloud_refused"])
    except Exception:   # noqa - not installed / not started
        pass
    _oll.clear(); _oll.update(st)
    return dict(st)


# ============================================================================== fixed answers (code, no model)
NUM = re.compile(r"(?<![\w.])(D?\d{3,5})(?![\w.])", re.I)
STEP = re.compile(r"\b(?:step|phase|stage|pagu|pagla|paglu)\s*(?:no\.?|number|#)?\s*(\d{1,2})\b|\b(\d{1,2})\s*(?:st|nd|rd|th|mu|ma)?\s*(?:step|phase|pagu|pagla)\b", re.I)
WHY = re.compile(r"\b(why|kem|karan|reason|kyu|kyun|compare|sarkh\w*|difference|farak|suggest|improve|sudhar\w*|should|joie|root cause|trend)\b", re.I)
THIS = re.compile(r"\b(this|aa|open|current|aaj|hal|latest|last|chhell\w*|chell\w*|newest|navo|navu)\s+batch\b", re.I)
LATEST = re.compile(r"\b(latest|last|chhell\w*|chell\w*|newest|most recent)\s+batch\b", re.I)
RESULT = re.compile(r"\b(result|status|verdict|summary|samjav\w*|explain|kevu|kevo|shu\s+che|ph|sg|predict\w*|lab|score|pass|fail\w*|success|detail\w*|vigat|bata\w*|parinam|how did)\b", re.I)
RANGE = re.compile(r"\b(range|allowed|spec\w*|limit\w*|maryada|seema|rang|min|max|between|accept\w*)\b", re.I)
PHSG = re.compile(r"\b(ph|sg|specific gravity|density|ghanat\w*)\b", re.I)
ANOM = re.compile(r"\b(anomal\w*|problem\w*|issue\w*|garbad|bhool|deviation\w*|out of range)\b", re.I)
FAILS = re.compile(r"\b(fail\w*|nishfal|rejected|bad)\b", re.I)
MANY = re.compile(r"\b(batches|which|kaya|kai|list|ketla|how many|all|badha)\b", re.I)

# "what time is it" / "today's date": the whole question is about the clock (answered from this computer's clock)
CLOCK = [
    re.compile(r"^(?:(?:hey|hi|hello|ok|okay|please|plz|pls)[\s,!.]+)*"
               r"(?:what(?:'s|\s+is)\s+(?:the\s+(?:current\s+|exact\s+)?|current\s+)(?:time|date|day)(?:\s+(?:now|today|right\s+now))?"
               r"|what(?:'s|\s+is)\s+(?:the\s+)?date(?:\s+today)?|what(?:'s|\s+is)\s+today'?s?\s+date|what\s+day\s+is\s+(?:it|today)"
               r"|what\s+time(?:\s+(?:is\s+it|now|is\s+it\s+now))?|(?:current|today'?s?)\s+(?:time|date)|tell\s+(?:me\s+)?the\s+(?:time|date)(?:\s+now)?"
               r"|(?:the\s+)?(?:time|date|clock)(?:\s+now)?|time\s+please)[\s?!.]*$", re.I),
    re.compile(r"^(?:atyare|abhi|aaje?|aaj|hamna|hal)?\s*(?:ketla\s+va+gya(?:\s+ch+e)?|kitne\s+baje(?:\s+(?:hai|hain|he))?|kya\s+time\s+(?:hua|ho\s+gaya|hai)"
               r"|(?:time|samay)\s+(?:su|shu|kya)\s+(?:thayo|thayu|che|chhe|hua|hai)"
               r"|(?:ki|ni|nu)?\s*(?:tarikh|tareekh|tarik|date)\s+(?:su|shu|kai|kya|kaun\s*si)\s*(?:che|chhe|hai)?)[\s?!.]*$", re.I),
    re.compile(r"કેટલા\s*વાગ્યા|આજે?\s*(?:કઈ|કઇ)?\s*તારીખ|તારીખ\s*(?:શું|કઈ|કઇ)|સમય\s*શું|कितने\s*बजे|क्या\s*समय|समय\s*क्या|आज\s*(?:की\s*)?(?:तारीख|तिथि)|तारीख\s*क्या"),
]
NOT_CLOCK = re.compile(r"batch|step|phase|stage|anomal|બેચ|બૅચ|बैच|स्टेप|સ્ટેપ", re.I)   # a question about the data, not about the clock
# how long a batch (or its steps) took: answered from the batch's own step timings
DURATION = re.compile(r"\b(?:how\s+long|how\s+much\s+time|duration|run\s*time|cycle\s+time|total\s+time|time\s+taken|took|timing"
                      r"|ketlo\s+(?:time|samay)|kitna\s+(?:time|samay)|kitni\s+der|kitne\s+ghante|time\s+(?:lagyo|lagyu|laga|lagi|lidho))\b|કેટલો\s*સમય|कितना\s*समय", re.I)
TIME_WORD = re.compile(r"\b(?:time|samay)\b|સમય|समय", re.I)   # "batch 3815 time": enough when the batch is named in the question
# a question about many batches: the open batch's timing would not answer it
RANK = re.compile(r"\b(?:which|most|longest|slowest|fastest|shortest|quickest|all|every|batches|compare|kaya|kayo|kai|kaun\s*s[aei]|sabse|saathi|sauthi|vadhare|vadhu|badha)\b", re.I)
# questions where today's date helps the local model ("how many days ago ...")
DATE_WORDS = re.compile(r"\b(?:today|yesterday|tomorrow|tonight|ago|days?|weeks?|months?|years?|dated?|when|now|recent|aaje?|aaj|kal|kyare|kab|hamna|atyare|abhi|pehle|pahela|pachhi)\b"
                        r"|આજે|ગઈકાલે|ક્યારે|आज|कल|कब", re.I)


def _f(v, d):
    return "—" if v is None else f"{v:.{d}f}"


class FixedAnswers:
    def __init__(self, tools):
        self.t = tools

    def _batch_ref(self, text, open_batch):
        m = NUM.search(text)
        if m:
            return m.group(1)
        if LATEST.search(text):
            rows = self.t.list_batches(limit=1)["rows"]
            return rows[0]["batch_id"] if rows else None
        if THIS.search(text) and open_batch:
            return open_batch
        return None

    def answer(self, text: str, open_batch=None, model_available=False) -> str | None:
        """Markdown for a fixed question, or None when the question is free-form."""
        q = (text or "").strip()
        if not q or (model_available and WHY.search(q)):
            return None
        sm = STEP.search(q)
        bid = self._batch_ref(q, open_batch)
        try:
            if self.is_clock_query(q):
                return self.clock()
            if sm:
                n = int(sm.group(1) or sm.group(2))
                if 1 <= n <= 14:
                    return self.step(n, bid)
            if ANOM.search(q) and (bid or open_batch):
                kinds = [k for k in ("quality", "time") if re.search(k if k == "quality" else r"\b(time|samay|slow|late|duration)\b", q, re.I)] or ["quality", "time"]
                return self.anomalies(bid or open_batch, kinds)
            tb = bid or (open_batch if DURATION.search(q) and not RANK.search(q) else None)
            if tb and (DURATION.search(q) or (bid and TIME_WORD.search(q))):
                return self.batch_timing(tb)
            if FAILS.search(q) and MANY.search(q) and not NUM.search(q):
                return self.failed()
            if PHSG.search(q) and RANGE.search(q) and not bid:
                return self.range()
            if bid and (RESULT.search(q) or len(q.split()) <= 4):
                return self.result(bid)
            for rx, how in HOWTO:
                if rx.search(q):
                    return how
            return glossary(q, self.t)
        except LookupError as ex:
            return f"{ex}"
        return None

    # ---- the answers
    def result(self, bid) -> str:
        b = self.t.get_batch(bid)
        v, ph, sg, lab = b["verdict"], b["ph"], b["sg"], b["lab_result"] or {}
        tc = b["anomaly_tables"] or {}
        row = lambda name, p, labv, d, spec: f"| {name} | {_f(labv, d)} | {_f(p['predicted'], d)} ({_f(p['likely_range_90pct'][0], d)} – {_f(p['likely_range_90pct'][1], d)}) | {spec[0]:.{d}f} – {spec[1]:.{d}f} |"
        st = b["step"]
        lines = [f"**Batch {b['batch_id']} — {v['title']}** ({v['why']}).", "",
                 "| | Lab result | Predicted (likely range) | Allowed |", "|---|---|---|---|",
                 row("pH", ph, lab.get("ph"), 2, (9.0, 10.3)), row("SG", sg, lab.get("sg"), 3, (1.58, 1.65)), "",
                 f"- Step: {st['current']} of 14 ({'finished' if st['finished'] else 'in progress'})"]
        if tc:
            lines.append(f"- Quality anomalies: {tc['quality']['n']} (to watch: {tc['quality']['watch']}) · Time anomalies: {tc['time']['n']} (to watch: {tc['time']['watch']})")
        if b.get("batch_score"):
            s = b["batch_score"]; lines.append(f"- Batch score: {s['score']} ({'★' * s['stars'] or 'no stars'})")
        rel = b.get("prediction_reliability") or {}
        if rel.get("level"):
            lines.append(f"- Prediction reliability: {rel['level']}" + (f" — {rel.get('reason')}" if rel.get("reason") else ""))
        lines += ["", f"_From the stored result of {b['file']}, checked {b['checked_at']}._"]
        return "\n".join(lines)

    def failed(self) -> str:
        r = self.t.list_batches(limit=40, verdict="Fail")
        rows = r["rows"]; counts = r["verdict_counts_of_all_rows_before_the_verdict_filter"]
        if not rows:
            return f"No stored batch has the verdict **Fail**. (Stored batches: {', '.join(f'{k} {v}' for k, v in counts.items()) or 'none'}.)"
        out = [f"**{counts.get('Fail', len(rows))} batches are Fail** (of {sum(counts.values())} stored; {', '.join(f'{k} {v}' for k, v in counts.items())}).", "",
               "| Batch | Checked | Lab pH | Lab SG | Quality anomalies | Time anomalies |", "|---|---|---|---|---|---|"]
        for x in rows:
            out.append(f"| {x['batch_id']} | {str(x['checked_at'])[:16]} | {_f(x['lab_ph'], 2)} | {_f(x['lab_sg'], 3)} | {x['quality_anomalies']} | {x['time_anomalies']} |")
        out += ["", "_A batch is Fail when pH or SG is outside the allowed range or it has at least one quality anomaly (time anomalies alone do not fail a batch)._"]
        return "\n".join(out)

    @staticmethod
    def range() -> str:
        return ("**Allowed range (release spec)**\n\n| | From | To |\n|---|---|---|\n| pH | 9.00 | 10.30 |\n| SG (specific gravity) | 1.58 | 1.65 |\n\n"
                "The lab result is used when there is one; otherwise the system's prediction. A finished batch outside this range is **Fail**.")

    def anomalies(self, bid, kinds) -> str:
        out = []
        for k in kinds:
            r = self.t.get_anomalies(bid, k, level="all")
            if "note" in r:
                out.append(f"**{k.title()} anomalies:** {r['note']}"); continue
            c = r["counts"] or {}
            rows = [x for x in r["rows"] if x.get("level") in ("anomaly", "watch")][:12]
            out.append(f"**{k.title()} anomalies of batch {r['batch_id']}: {c.get('n', 0)}** (to watch: {c.get('watch', 0)}, values checked: {c.get('rows', 0)})")
            if rows:
                ref = "target" if k == "quality" else "ideal"
                out += ["", f"| Step | Where | What | Value | {ref.title()} | Score | Level |", "|---|---|---|---|---|---|---|"]
                for x in rows:
                    what = x.get("property") or x.get("metric") or ""
                    where = " / ".join(filter(None, [x.get("unit"), x.get("operation")]))
                    out.append(f"| {x.get('step')} | {where} | {what} {x.get('uom') or ''} | {x.get('value')} | {x.get(ref)} | {x.get('score')} | {x.get('level')} |")
            out.append("")
        out.append("_Score: 100 or more = anomaly, 50–99 = to watch._")
        return "\n".join(out)

    def step(self, n, bid=None) -> str:
        r = self.t.get_step(n, bid)
        p, e = r["plan"], r["plain_explanation"]
        out = [f"**Step {n}: {p.get('name') or e.get('name')}**", ""]
        if p.get("unit"):
            band = p.get("dur_band") or []
            out.append(f"- Tank / unit: {p['unit']} · planned time {p.get('dur_target')} min" + (f" (normal {band[0]}–{band[1]} min)" if len(band) == 2 else ""))
        for key, label in (("what", "What happens"), ("why", "Why it matters"), ("risk", "Risk")):
            if e.get(key):
                out.append(f"- {label}: {e[key]}")
        if r.get("batch"):
            tb = r["batch"]; tm = tb.get("timing") or {}
            out += ["", f"**Batch {tb['batch_id']} in step {n}:** " + (f"{tm.get('duration_min')} min (plan {tm.get('target_min')} min, {tm.get('timing_status')})" if tm else "no timing record") +
                    f" · quality rows {len(tb['quality_rows'])}, time rows {len(tb['time_rows'])}, findings {len(tb['engine_findings'])}"]
        return "\n".join(out)

    @staticmethod
    def is_clock_query(text: str) -> bool:
        q = (text or "").strip()
        if not q or NUM.search(q) or NOT_CLOCK.search(q):
            return False
        return any(p.search(q) for p in CLOCK)

    @staticmethod
    def clock() -> str:
        now = datetime.now()
        return f"It is **{now.strftime('%I:%M %p').lstrip('0')}** on **{now:%A, %d %B %Y}**, by the clock of the computer that runs this dashboard."

    def batch_timing(self, bid) -> str:
        b = self.t.get_batch(bid)
        v, st = b.get("verdict") or {}, b.get("step") or {}
        ts = b.get("timing_summary") or {}
        tq = (b.get("anomaly_tables") or {}).get("time") or {}
        state = "finished" if st.get("finished") else f"in progress, step {st.get('current', '?')} of 14"
        lines = [f"**Batch {b['batch_id']} — time** ({v.get('title', 'unknown')}, {state})", ""]
        act, tgt, var = ts.get("total_actual_min"), ts.get("total_target_min"), ts.get("variance_min")
        if act is None:
            lines.append("- No step times are recorded for this batch.")
        else:
            lines.append(f"- Working time: {act:.0f} min ({act / 60:.1f} h)" + (f", plan {tgt:.0f} min" if tgt is not None else ""))
            if var is not None:
                lines.append(f"- {abs(var):.0f} min {'slower' if var > 0 else 'faster'} than the plan" if round(var) else "- Exactly on plan")
            lines.append(f"- Steps: {ts.get('on_time_phases', 0)} on time, {ts.get('delayed_phases', 0)} delayed, {ts.get('fast_phases', 0)} fast")
            slow = sorted((s for s in (b.get("timing_per_step") or []) if (s.get("variance_min") or 0) > 0), key=lambda s: -s["variance_min"])[:3]
            if slow:
                lines.append("- Most delayed: " + ", ".join(f"step {s['phase']}" + (f" {s['short']}" if s.get("short") else "") + f" +{s['variance_min']:.0f} min" for s in slow))
        lines.append(f"- Time anomalies: {tq.get('n', 0)} (to watch: {tq.get('watch', 0)})")
        if b.get("checked_at"):
            lines.append(f"- Checked: {b['checked_at']}")
        return "\n".join(lines)


SMALL = [  # greetings / thanks / "who are you" in English, Gujarati and Hindi (also in Latin letters) -> an instant English reply
    (re.compile(r"^\s*(hi+|hello+|hey+|hii+|namaste|namaskar|kem\s*cho|kem\s*che|jai\s*shri\s*krishna|good\s*(morning|afternoon|evening)|नमस्ते|નમસ્તે)\b[\s!.?]*$", re.I),
     "Hello! I'm the C.A.D.I. AI of Colgate. Ask me anything — for example the result of a batch, which batches failed, the anomalies of a batch, a production step, or any general question."),
    (re.compile(r"^\s*(thanks?|thank\s*you|thx|ty|aabhar|abhar|dhanyavad|shukriya|ok(ay)?|great|nice|good)\b[\s!.?]*$", re.I), "Glad I could help! Ask me anything else whenever you like."),
    (re.compile(r"^\s*(who\s+are\s+you|what\s+are\s+you|what\s+can\s+you\s+do|help|tame\s+kon\s+cho|tu\s+kon\s+che|tum\s+kaun\s+ho|aap\s+kaun\s+ho|what('?s|\s+is)\s+your\s+name|your\s+name|tamaru\s+na+m(\s+(shu|su)\s+che)?|tara\s+na+m(\s+(shu|su)\s+che)?|tera\s+na+m(\s+kya\s+hai)?|aapka\s+na+m(\s+kya\s+hai)?)\b[\s!.?]*$", re.I),
     "I'm C.A.D.I. — Colgate Anomaly & Digital-twin Intelligence, the AI of Colgate in the Colgate Anomaly Detection dashboard. I can explain batch results, list failed batches, show quality and time anomalies, describe the 14 production steps, read the files you add, and answer general questions. I always answer in English."),
]


def small_talk(text: str) -> str | None:
    for rx, reply in SMALL:
        if rx.search(text or ""):
            return reply
    return None


PRE = re.compile(r"^(what\s+is|what's|whats|what\s+are|what\s+does|what\s+do\s+you\s+mean\s+by|define|meaning\s+of|explain|tell\s+me\s+about)\s+", re.I)
SUF = re.compile(r"\s+(etle\s+shu(\s+che|\s+chhe)?|shu\s+che|shu\s+chhe|shu\s+hoy|no\s+matlab|nu\s+matlab|matlab|kya\s+hai|kya\s+hota\s+hai|means?|meaning)$", re.I)
GLOSSARY = [   # the dashboard's own words, answered by code (exact, instant); each pattern must match the whole asked term
    (re.compile(r"(14\s+|fourteen\s+|all\s+|production\s+)?(steps|phases|stages)", re.I), "STEPS"),
    (re.compile(r"quality\s+anomal(y|ies)", re.I),
     "**Quality anomaly**: an amount or setting in the batch (for example a weight, temperature or vacuum) that is outside the plant's normal range for that step. "
     "Each checked value gets a score: **100 or more = anomaly**, 50–99 = *to watch*. One quality anomaly makes a finished batch **Fail**. "
     "See the page *Anomaly Detection → Quality anomalies*."),
    (re.compile(r"time\s+anomal(y|ies)", re.I),
     "**Time anomaly**: a production step that ran slower than in the plant's ideal batch. Score **100 or more = anomaly**, 50–99 = *to watch*. "
     "Time anomalies alone do **not** fail a batch, but they lower the batch score. See *Anomaly Detection → Time anomalies*."),
    (re.compile(r"(batch\s+)?(score|stars?)", re.I),
     "**Batch score**: starts at 100 and loses points — 30 for each of pH / SG outside the allowed range, 10 per quality anomaly (at most 40), "
     "4 per time anomaly (at most 20) and 1 per value to watch (at most 10). Stars: ★★★ from 85, ★★ from 60, ★ from 35."),
    (re.compile(r"likely\s+range|confidence|(prediction\s+)?reliability", re.I),
     "**Likely range**: the system predicts the final pH and SG; the likely range is where the true value falls 9 times out of 10. "
     "**Prediction reliability** (high / medium / low) drops when readings are missing from the files and typical values had to be used instead."),
    (re.compile(r"verdict|success|fail(ure|ed)?|in\s+progress|(successful|failed|fail)\s+batch", re.I),
     "**Verdict of a batch**\n\n- **In progress**: not all 14 steps are done.\n- **Fail**: pH or SG outside the allowed range (pH 9.00–10.30, SG 1.58–1.65), "
     "or at least one quality anomaly.\n- **Not enough data**: no pH / SG value.\n- **Success**: finished, pH and SG inside the range, no quality anomaly.\n\n"
     "The lab result is used when there is one, otherwise the prediction. Time anomalies alone do not fail a batch."),
    (re.compile(r"anomal(y|ies)", re.I),
     "**Anomaly**: something in a batch that is clearly different from normal. This dashboard has two kinds: **quality anomalies** "
     "(an amount or setting outside the normal range — these fail a batch) and **time anomalies** (a step slower than in the ideal batch). "
     "Score 100 or more = anomaly, 50–99 = to watch."),
    (re.compile(r"sg|specific\s+gravity|density", re.I),
     "**Specific gravity (SG)**: how heavy the paste is for its size, compared with water (water = 1.00). Here the allowed range is **1.58 to 1.65**. "
     "Too low often means air in the paste; too high means it is too thick or dense."),
    (re.compile(r"ph", re.I),
     "**pH**: how acidic or alkaline something is, on a scale from 0 to 14 (7 = neutral, above 7 = alkaline). "
     "For this toothpaste the allowed range is **9.00 to 10.30**."),
]
HOWTO = [   # how-to questions about this website, answered by code from START_HERE.md
    (re.compile(r"(?=.*\b(live\s+(database|db|data)|sql\s*server|database|\bdb\b)).*\b(connect\w*|set\s*up|setup|jod\w*|link|how|kem|kaise|start|chalu|use)\b", re.I),
     "**How to connect the live database**\n\n"
     "1. Ask IT for the **server name** (for example `PLANTSQL01\\INBATCH`), the **database name** of the batch history and a **read-only** login — or use the Windows account of this computer.\n"
     "2. Press **Upload batch → Live database**, fill them in and press **Test connection**: every table gets a ✓ or ✗.\n"
     "3. Press **Save & go live**. A red **LIVE** sign appears at the top. The newest batches are checked every minute, and the open batch page updates by itself.\n"
     "4. **Stop live** (or the switch *Live data On/Off*) turns it off. Uploading files keeps working all the time.\n\n"
     "No plant server at hand? Choose **Demo database → Start the live demo**. The password is never saved: after a restart, enter it again."),
]


def glossary(text: str, tools=None) -> str | None:
    """A dashboard word asked about ("what is a time anomaly?", "SG etle shu?", "pH") -> its exact meaning; None otherwise."""
    q = (text or "").strip().rstrip("?!. ").strip()
    term = SUF.sub("", PRE.sub("", q)).strip()
    if not term or (term == q and len(q.split()) > 3):      # neither asked as a definition nor a bare short word
        return None
    term = re.sub(r"\s+(mean|means)$", "", re.sub(r"^(a|an|the)\s+", "", term, flags=re.I), flags=re.I).strip()
    for rx, ans in GLOSSARY:
        if rx.fullmatch(term):
            if ans != "STEPS":
                return ans
            rows = []
            for n in range(1, 15):
                try:
                    s = tools.get_step(n); rows.append(f"{n}. {s['plan'].get('name') or s['plain_explanation'].get('name')}")
                except Exception:   # noqa
                    pass
            return ("**The 14 production steps**\n\n" + "\n".join(rows) + "\n\nAsk *step 8* (any number) for the details of one step.") if rows else None
    return None


# ============================================================================== local model (Ollama)
OLLAMA_RULES = ("You are C.A.D.I. (Colgate Anomaly & Digital-twin Intelligence), the AI of Colgate in the 'Colgate Anomaly Detection' dashboard (toothpaste batches, 14 production steps, lab and predicted pH / SG, "
                "quality and time anomalies). Always answer in English, whatever language the question uses (Gujarati or Hindi, also in Latin letters). "
                "Answer every question. Facts about this plant (its batches, numbers, steps, files, this dashboard) come only from the DATA; "
                f"if such a fact is not there, say \"{NOT_IN_DATA}\" and never invent numbers. "
                "If asked why and the DATA gives no reason, say that the data does not record the reason, then name the usual general reasons and say they are general. "
                "Answer anything else (greetings, general knowledge, science, definitions, how-to, advice) from your own knowledge. "
                "Be clear and short: 2 to 4 sentences unless more detail is asked for.")
NO_DATA = "(none needed)"
DATA_WORDS = re.compile(r"\b(batch\w*|ph|sg|anomal\w*|step|phase|result|predict\w*|lab|score|quality|time|fail\w*|success|vacuum|timing|reading)\b", re.I)
PLANT = re.compile(r"\b(batch\w*|anomal\w*|step|steps|phase|lab|predict\w*|score|verdict|dashboard|website|page|upload\w*|plant|tank|recipe|reading\w*|"
                   r"sensor|mixer|vacuum|lot|train|file\w*|database|login|model\w*|colgate|"
                   r"fail\w*|pass\w*|success\w*|ph|sg|quality|our|amar\w*|aapd\w*|this\s+(batch|page|site))\b", re.I)


def general_context(tools, open_batch) -> str:
    """DATA for a general question: the open batch's text all the same - Ollama has it read already (from the warm-up or the question
    before), so it costs nothing, while leaving it out would make the next question about the batch read it all again (minutes here)."""
    if open_batch:
        try:
            return _batch_text(tools.get_batch(open_batch))
        except Exception:   # noqa
            pass
    return NO_DATA


def about_plant(text: str, open_batch=None) -> bool:
    """True when the question needs this plant's data (a batch, a step, the website); general questions get no data at all."""
    return bool(NUM.search(text) or STEP.search(text) or PLANT.search(text))


def _sections(text: str):
    parts, cur, head = [], [], ""
    for line in text.splitlines():
        if line.startswith("#"):
            if cur:
                parts.append((head, "\n".join(cur)))
            head, cur = line.strip("# ").strip(), [line]
        else:
            cur.append(line)
    if cur:
        parts.append((head, "\n".join(cur)))
    return parts


def _batch_text(b) -> str:
    v, ph, sg, lab = b["verdict"], b["ph"], b["sg"], b.get("lab_result") or {}
    st, sc, rel, tc, ts = b.get("step") or {}, b.get("batch_score"), b.get("prediction_reliability") or {}, b.get("anomaly_tables"), b.get("timing_summary") or {}
    pr = lambda p, d: f"{_f(p['predicted'], d)} (likely {_f(p['likely_range_90pct'][0], d)}-{_f(p['likely_range_90pct'][1], d)})"
    s = [f"BATCH {b['batch_id']} (file {b.get('file')}, checked {b.get('checked_at')}): verdict {v['title']} - {v['why']}.",
         f"Step {st.get('current')} of 14 ({'finished' if st.get('finished') else 'in progress'}).",
         f"Lab result: pH {_f(lab.get('ph'), 2)}, SG {_f(lab.get('sg'), 3)}. Predicted: pH {pr(ph, 2)}, SG {pr(sg, 3)}. Allowed: pH 9.00-10.30, SG 1.58-1.65."]
    if sc:
        s.append(f"Batch score {sc['score']} of 100, {sc['stars']} stars" + (" (points off: " + ", ".join(f"{k} {p}" for k, p in sc["points_taken_off"].items()) + ")." if sc.get("points_taken_off") else "."))
    if tc:
        s.append(f"Quality anomalies {tc['quality']['n']} (to watch {tc['quality']['watch']}, {tc['quality']['rows']} values checked); time anomalies {tc['time']['n']} (to watch {tc['time']['watch']}).")
    if rel.get("level"):
        s.append(f"Prediction reliability {rel['level']}" + (f": {rel['reason']}." if rel.get("reason") else "."))
    if ts.get("total_actual_min") is not None:
        s.append(f"Total time {ts['total_actual_min']} min against {ts.get('total_target_min')} min planned ({ts.get('delayed_phases')} steps delayed).")
    rows = [x for x in (b.get("top_quality_rows") or [])[:3] + (b.get("top_time_rows") or [])[:3] if x.get("level") in ("anomaly", "watch")]
    for x in rows:
        ref = x.get("target") if x.get("target") is not None else x.get("ideal")
        s.append(f"- {x.get('level')}: step {x.get('step')} {x.get('operation') or ''} {x.get('property') or x.get('metric')} = {x.get('value')} {x.get('uom') or ''} (normal {ref}, score {x.get('score')}).")
    slow = sorted([t for t in b.get("timing_per_step") or [] if (t.get("variance_min") or 0) > 0], key=lambda t: -t["variance_min"])[:3]
    if slow:
        s.append("Slowest steps: " + "; ".join(f"step {t['phase']} {t.get('short')} {t['duration_min']} min (plan {t['target_min']})" for t in slow) + ".")
    return "\n".join(s)


def build_context(tools, docs: str, text: str, open_batch, files, limit_chars=2500) -> tuple[str, list]:
    """Only the data this question needs; returns (context, notes for the person)."""
    out, notes = [], []
    ids = list(dict.fromkeys(NUM.findall(text)))[:3]
    named = bool(ids)
    if not ids and open_batch:      # the open batch always comes first: Ollama has read it already (warm-up / the question before)
        ids = [open_batch]
    for bid in ids:          # plain sentences, not JSON: far fewer words for the slow local model to read
        try:
            out.append(_batch_text(tools.get_batch(bid)))
        except LookupError as ex:
            out.append(f"BATCH {bid}: {ex}")
    n_batch = len(out)
    if re.search(r"\bbatches\b", text, re.I) or (not named and (MANY.search(text) or re.search(r"\b(count|total|rate|percent\w*|average|avg)\b", text, re.I))):
        r = tools.list_batches(limit=30)
        c = r["verdict_counts_of_all_rows_before_the_verdict_filter"]
        out.append(f"STORED BATCHES: {sum(c.values())} in total (" + ", ".join(f"{k} {v}" for k, v in c.items()) + "). Newest first - batch: verdict, lab pH, lab SG, quality anomalies, time anomalies:\n" +
                   "\n".join(f"{x['batch_id']}: {x['verdict']}, pH {_f(x['lab_ph'], 2)}, SG {_f(x['lab_sg'], 3)}, Q {x['quality_anomalies']}, T {x['time_anomalies']}" for x in r["rows"]))
    for m in STEP.finditer(text):
        n = int(m.group(1) or m.group(2))
        if 1 <= n <= 14:
            s = tools.get_step(n); p, e = s["plan"], s["plain_explanation"]
            out.append(f"STEP {n}: {p.get('name') or e.get('name')}; unit {p.get('unit')}; planned {p.get('dur_target')} min. " +
                       " ".join(f"{k.title()}: {e[k]}" for k in ("what", "why", "risk") if e.get(k)))
    words = {w for w in re.findall(r"[a-z]{4,}", text.lower())}
    scored = sorted(((sum(1 for w in words if w in body.lower()), head, body) for head, body in _sections(docs)), key=lambda x: -x[0])
    no_docs = named or len(out) > n_batch or (out and DATA_WORDS.search(text))   # the batch / step / list data answers it
    for sc, head, body in ([] if no_docs else scored[:2]):    # documents only when needed: every 100 words cost ~30 s here
        if sc >= 2:
            out.append(f"DOCUMENT '{head}':\n{body[:900]}")
    for f in files:
        for blk in f["blocks"]:
            if blk.get("type") == "text":
                out.append(blk["text"][:6000])
            else:
                notes.append(f"{f['name']}: pictures and PDF pages cannot be read by the local model (only text, Word, Excel, PowerPoint and sound transcripts).")
    ctx = "\n\n".join(out) or "(no stored data matched this question)"
    if files:
        limit_chars = max(limit_chars, 6500)        # a file the person added is what the question is about
    if len(ctx) > limit_chars:
        ctx = ctx[:limit_chars] + "\n[DATA cut here]"
    return ctx, list(dict.fromkeys(notes))


EN = "\n(Answer in English.)"   # small local models drift into the language of the question without it
GENERAL = "\n(A general question: answer it from your own knowledge, not from the DATA.)"   # added by code when it sorted the question so
SHOTS = [  # fixed examples: always the same text, so Ollama keeps them read in memory (the start of every prompt is not read again)
    {"role": "user", "content": "DATA:\nBATCH 1001: verdict Success; lab pH 9.70.\n\nQUESTION: Who made batch 1001?"}, {"role": "assistant", "content": NOT_IN_DATA},
    {"role": "user", "content": "DATA:\nBATCH 1001: verdict Success; lab pH 9.70.\n\nQUESTION: Batch 1001 nu lab pH?"}, {"role": "assistant", "content": "Batch 1001: lab pH 9.70."},
    {"role": "user", "content": f"DATA:\nBATCH 1001: verdict Success; lab pH 9.70.\n\nQUESTION: pani etle shu?{GENERAL}"},
    {"role": "assistant", "content": "Water (H2O) is a clear liquid made of hydrogen and oxygen. It covers most of the Earth and every living thing needs it."},
    {"role": "user", "content": f"DATA:\nBATCH 1001: verdict Success; lab pH 9.70.\n\nQUESTION: chaa kem banay?{GENERAL}"},
    {"role": "assistant", "content": "To make tea: boil water, add tea leaves and let them simmer for 2-3 minutes, add milk and sugar if you like, boil once more and strain it into a cup."}]


FOLLOW = re.compile(r"\b(why|kem|kyu|kyun|how\s+come|more|detail\w*|vadhu|vistar\w*|again|pharithi|it|this|that|these|those|aa|e|ena|enu|teni|aane|and|also|pan|what\s+about|su\s+karvu|shu\s+karvu|what\s+should)\b", re.I)
SHORT_EN = [   # short Gujarati / Hindi follow-ups -> plain English, which the small local model understands far better
    (re.compile(r"^(aa\s+|e\s+|aavu\s+)?(why|kem|kyu|kyun)(\s+(thayu|thay|che|hua|hai|aavu\s+thayu|aisa\s+hua))?\s*\??$", re.I), "Why did this happen?"),
    (re.compile(r"^(aisa\s+)?kyu(n)?\s+hua\s*\??$", re.I), "Why did this happen?"),
    (re.compile(r"^(vadhu|detail\s*ma|vistar\s*thi|more|tell\s+me\s+more|explain\s+more|aur\s+batao)(\s+(samjavo|samjao|kaho|batao|explain|please))?\s*\??$", re.I), "Explain this in more detail."),
    (re.compile(r"^(have\s+)?(shu|su)\s+karvu\s*(joie|joiye)?\s*\??$", re.I), "What should be done about this?"),
]


def is_follow_up(text: str) -> bool:
    """A short question without a new batch or step that refers back ("why?", "explain more", "aa kem thayu?", "and SG?")."""
    t = (text or "").strip()
    n = len(t.split())
    return n <= 8 and not NUM.search(t) and not STEP.search(t) and (n <= 2 or bool(FOLLOW.search(t)))


def follow_up_text(text: str) -> str:
    t = (text or "").strip()
    for rx, en in SHORT_EN:
        if rx.match(t):
            return en
    return t


def _now_note(question: str) -> str:
    """Today's date for a question about days or dates. It goes at the END of the prompt: the start (rules, examples, data)
    must stay the same text every time, or Ollama reads all of it again, which takes minutes on this computer."""
    if not DATE_WORDS.search(question or ""):
        return ""
    now = datetime.now()
    return f"\n(Today is {now:%A, %d %B %Y}; the time is {now.strftime('%I:%M %p').lstrip('0')}.)"


def _request(question: str, context: str, prev=None, stream=True, num_predict=350, general=False):
    """prev = the last exchange {q, ctx, a}: sent as a real chat turn with ITS data, so the prompt starts exactly like the last one
    (rules, examples, data, question, answer) - Ollama has all that read already and only the new question is read."""
    no_think = " /no_think" if OLLAMA_MODEL.lower().startswith("qwen3") else ""     # qwen3's own switch: answer without the reasoning text
    msgs = [{"role": "system", "content": OLLAMA_RULES}] + SHOTS
    now = _now_note(question)
    if prev:
        msgs += [{"role": "user", "content": f"DATA:\n{prev['ctx']}\n\nQUESTION: {prev['q']}{GENERAL if prev.get('general') else ''}{EN}{no_think}"}, {"role": "assistant", "content": prev["a"][:600]},
                 {"role": "user", "content": f"QUESTION: {follow_up_text(question)}{now}{EN}{no_think}"}]
    else:
        msgs += [{"role": "user", "content": f"DATA:\n{context}\n\nQUESTION: {question}{GENERAL if general else ''}{now}{EN}{no_think}"}]
    body = json.dumps({"model": OLLAMA_MODEL, "messages": msgs, "stream": stream, "think": False, "keep_alive": "30m",
                       "options": {"temperature": 0.2, "num_ctx": 4096, "num_predict": num_predict}}).encode()
    return urllib.request.Request(OLLAMA_URL + "/api/chat", data=body, headers={"Content-Type": "application/json"})


_warm = {"t": 0.0, "busy": False, "batch": None, "want": None}


def ollama_warm(tools=None, open_batch=None):
    """In the background: load the model and read the fixed start of the prompt - and the open batch's data, which questions about
    that batch start with - so the person's question is not slowed by reading it (Ollama keeps the last prompt start in memory)."""
    if _is_cloud(OLLAMA_MODEL) or (open_batch == _warm["batch"] and time.time() - _warm["t"] < 20 * 60):
        return
    if _warm["busy"]:                   # one is running (e.g. the one at server start): do this batch right after it
        _warm["want"] = (tools, open_batch)
        return
    _warm["busy"] = True

    def run(tools, open_batch):
        while True:
            try:
                ctx = NO_DATA
                if tools is not None and open_batch:
                    try:
                        ctx = _batch_text(tools.get_batch(open_batch))
                    except Exception:   # noqa - unknown batch: warm the fixed part only
                        pass
                ease_cpu()
                with urllib.request.urlopen(_request("hello", ctx, stream=False, num_predict=1), timeout=900) as r:
                    r.read()
                _warm["t"] = time.time(); _warm["batch"] = open_batch
            except Exception:   # noqa - Ollama stopped: the next question says so
                pass
            nxt, _warm["want"] = _warm["want"], None
            if not nxt or nxt[1] == _warm["batch"]:
                break
            tools, open_batch = nxt
        _warm["busy"] = False
    import threading
    threading.Thread(target=run, args=(tools, open_batch), daemon=True, name="ollama-warm").start()


def ollama_stream(question: str, context: str, prev=None, general=False):
    """Yield text pieces from the local model; raises RuntimeError with a readable reason."""
    if _is_cloud(OLLAMA_MODEL):
        raise RuntimeError("cloud models are not used; set OLLAMA_MODEL to a local model")
    req = _request(question, context, prev, general=general)
    try:
        _warm["t"] = time.time()            # the model stays loaded 30 minutes after each answer
        ease_cpu()                          # the browser on this PC stays usable while the AI works
        with urllib.request.urlopen(req, timeout=900) as r:
            in_think = False
            for line in r:
                if not line.strip():
                    continue
                ev = json.loads(line)
                if ev.get("error"):
                    raise RuntimeError(ev["error"])
                piece = (ev.get("message") or {}).get("content") or ""
                if "<think>" in piece:          # older Ollama ignores "think": false - hide the reasoning text
                    in_think = True; piece = piece.split("<think>")[0]
                if in_think:
                    if "</think>" in piece or "</think>" in (ev.get("message") or {}).get("content", ""):
                        in_think = False; piece = (ev.get("message") or {}).get("content", "").split("</think>", 1)[-1]
                    else:
                        continue
                if piece:
                    yield piece
                if ev.get("done"):
                    break
    except urllib.error.HTTPError as ex:
        try:
            msg = json.load(ex).get("error")
        except Exception:   # noqa
            msg = None
        raise RuntimeError(msg or f"the local AI answered {ex.code}")
    except urllib.error.URLError:
        raise RuntimeError("the local AI (Ollama) is not running on this computer")

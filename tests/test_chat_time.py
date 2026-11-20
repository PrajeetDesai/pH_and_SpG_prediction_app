"""The chat's clock / date answers: only questions about the clock get the clock, a batch's duration comes from its
step timings, and the local model's prompt start never changes (Ollama would otherwise read it all again)."""
import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin import chatlocal as L   # noqa: E402

CLOCK = ["what is the time now", "What time is it?", "what's the time", "time?", "date", "today's date", "what is today's date",
         "what day is today", "tell me the time", "ketla vagya?", "atyare ketla vagya che", "kitne baje hai", "kya time hua",
         "aaje tarikh shu che", "aaj ki tarikh kya hai", "કેટલા વાગ્યા?", "આજે કઈ તારીખ છે?", "कितने बजे हैं?", "आज की तारीख क्या है?"]
NOT_CLOCK = ["Which batches failed and why?", "What is the allowed range of pH and SG, and how is it predicted?",
             "How do I connect the live database?", "Explain the result of batch 3815 in simple words", "time anomaly kya hai?",
             "time anomaly shu che?", "show me the batches with time anomalies", "Which batch took the most time?",
             "કેટલા batch fail થયા?", "batch 3815 માં શું થયું?", "how long did batch 3815 take", "What is time?",
             "what is a time anomaly?", "batch 3815 time"]


class Tools:
    def get_batch(self, bid):
        return {"batch_id": bid, "verdict": {"title": "Success"}, "step": {"current": 14, "finished": True}, "checked_at": "2026-11-18 16:07",
                "timing_summary": {"total_actual_min": 330.0, "total_target_min": 295, "variance_min": 35.0,
                                   "on_time_phases": 10, "delayed_phases": 3, "fast_phases": 1},
                "timing_per_step": [{"phase": 8, "short": "Gel", "variance_min": 20.0}, {"phase": 2, "variance_min": -4}],
                "anomaly_tables": {"time": {"n": 2, "watch": 1}}}

    def list_batches(self, limit=1):
        return {"rows": [{"batch_id": "3815"}]}


def test_only_clock_questions_get_the_clock():
    assert [q for q in CLOCK if not L.FixedAnswers.is_clock_query(q)] == []
    assert [q for q in NOT_CLOCK if L.FixedAnswers.is_clock_query(q)] == []


def test_batch_duration_comes_from_the_step_timings():
    fa = L.FixedAnswers(Tools())
    assert fa.answer("what is the time now", open_batch="3815").startswith("It is **")
    for q, ob in [("how long did batch 3815 take", None), ("how long did it take?", "3815"), ("batch 3815 time", None)]:
        a = fa.answer(q, open_batch=ob)
        assert a.startswith("**Batch 3815 — time**") and "35 min slower than the plan" in a and "step 8 Gel +20 min" in a
    assert fa.answer("Which batch took the most time?", open_batch="3815") is None   # about many batches: not the open one's timing


def test_local_model_prompt_start_never_changes():
    msgs = [json.loads(L._request(q, "ctx", stream=False).data)["messages"] for q in ("hi", "how many days ago was batch 3815 made?")]
    assert all(m[0] == {"role": "system", "content": L.OLLAMA_RULES} for m in msgs)
    assert "Today is" not in msgs[0][-1]["content"] and "Today is" in msgs[1][-1]["content"]
    assert msgs[1][-1]["content"].endswith(L.EN)                                       # "(Answer in English.)" stays last

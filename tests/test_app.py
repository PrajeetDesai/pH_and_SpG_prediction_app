"""Server, history and calibration tests (pytest -q tests/)."""
import json, pathlib, sys, time
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "app"))
from cdc_twin import calibration as calib          # noqa: E402
from cdc_twin.history import History               # noqa: E402
from cdc_twin.explain import phase_explanations, ILLUSTRATION, PLAIN   # noqa: E402

HAVE_MODELS = (ROOT / "models" / "cdc_models.joblib").exists()


def test_calibration_leave_one_out_and_shrinkage():
    rows = [{"batch_id": "A", "raw_pred_ph": 9.60, "actual_ph": 9.70, "raw_pred_sg": 1.615, "actual_sg": 1.620},
            {"batch_id": "B", "raw_pred_ph": 9.65, "actual_ph": 9.65, "raw_pred_sg": None, "actual_sg": None}]
    c = calib.compute(rows)
    assert c["ph"]["n"] == 2 and abs(c["ph"]["offset"] - (0.10 + 0.0) / (2 + 1)) < 1e-3
    assert c["sg"]["n"] == 1 and abs(c["sg"]["offset"] - 0.005 / 2) < 1e-4
    loo = calib.compute(rows, exclude_batch_id="A")
    assert loo["ph"]["n"] == 1 and loo["ph"]["batches"] == ["B"] and loo["sg"]["n"] == 0
    p = calib.apply({"value": 9.60, "lo": 9.50, "hi": 9.70, "lo50": 9.55, "hi50": 9.65}, c, "ph")
    assert p["calibration"]["applied"] and abs(p["value"] - (9.60 + c["ph"]["offset"])) < 1e-9 and p["raw"]["value"] == 9.60
    q = calib.apply({"value": 1.615, "lo": 1.61, "hi": 1.62}, calib.compute([]), "sg")
    assert not q["calibration"]["applied"] and q["value"] == 1.615


def test_calibration_counts_each_batch_once():
    # the same real batch uploaded twice (or re-analysed at a later phase) must contribute one residual only
    rows = [{"batch_id": "A", "current_phase": 11, "raw_pred_ph": 9.50, "actual_ph": 9.70, "raw_pred_sg": None, "actual_sg": None},
            {"batch_id": "A", "current_phase": 14, "raw_pred_ph": 9.60, "actual_ph": 9.70, "raw_pred_sg": 1.615, "actual_sg": 1.620},
            {"batch_id": "A", "current_phase": 14, "raw_pred_ph": 9.60, "actual_ph": 9.70, "raw_pred_sg": 1.615, "actual_sg": 1.620},
            {"batch_id": "B", "current_phase": 14, "raw_pred_ph": 9.65, "actual_ph": 9.65, "raw_pred_sg": None, "actual_sg": None}]
    c = calib.compute(rows)
    assert c["ph"]["n"] == 2 and c["ph"]["batches"] == ["A", "B"] and c["ph"]["residuals"] == [0.1, 0.0]
    assert c["sg"]["n"] == 1
    assert calib.compute(rows, exclude_batch_id="A")["ph"]["batches"] == ["B"]


def test_history_roundtrip(tmp_path):
    h = History(tmp_path / "h.db")
    res = {"ok": True, "batch_ids": ["X1"], "elapsed_s": 1.0,
           "batches": {"X1": {"ok": True, "current_phase": 9, "progress_pct": 80.0, "status": {"complete": False},
                              "prediction": {"ph": {"value": 9.7, "lo": 9.6, "hi": 9.8, "raw": {"value": 9.65}}, "sg": {"value": 1.618, "lo": 1.61, "hi": 1.62}},
                              "actual": {"ph": None, "sg": None, "source": None},
                              "anomaly_summary": {"status": "warning", "by_severity": {"critical": 0, "warning": 2, "info": 1}, "n": 3},
                              "reliability": {"level": "ok"}}}}
    uid = h.record(res, "x.zip", b"zipbytes", source="upload")
    ups = h.list_uploads()
    assert len(ups) == 1 and ups[0]["batches"][0]["batch_id"] == "X1" and ups[0]["batches"][0]["raw_pred_ph"] == 9.65
    assert h.get_result(uid)["batch_ids"] == ["X1"] and h.get_file(uid)[1] == b"zipbytes"
    assert h.calibration_rows() == []                       # no actual yet
    res["batches"]["X1"]["actual"] = {"ph": 9.8, "sg": 1.62, "source": "entered"}
    h.record(res, "x.zip", b"zipbytes", source="upload")    # same upload id -> replaced
    assert len(h.calibration_rows()) == 1 and h.stats()["n_with_actual"] == 1
    h.set_calibration_flag(uid, "X1", False); assert h.calibration_rows() == []
    h.delete(uid); assert h.list_uploads() == []


def test_explanations_cover_all_phases():
    ex = phase_explanations()
    assert [e["n"] for e in ex] == list(range(1, 15))
    assert set(ILLUSTRATION) == set(range(1, 15)) and set(PLAIN) == set(range(1, 15))
    for e in ex:
        assert e["what"] and e["why"] and e["risk"] and e["illustration"]["label"]


@pytest.mark.skipif(not HAVE_MODELS, reason="train first")
def test_server_job_flow_and_history(tmp_path):
    import server
    app = server.create_app(ROOT / "models", tmp_path / "h.db", seed=False)
    client = app.test_client()
    assert client.get("/api/health").get_json()["models"] is True
    kb = client.get("/api/knowledge").get_json()
    assert len(kb["explanations"]) == 14 and len(kb["model_steps"]) == 8 and kb["phases"][6]["n"] == 7
    r = client.post("/api/samples/sample_in_progress_phase6.zip").get_json()
    jid = r["job"]
    for _ in range(600):
        j = client.get(f"/api/job/{jid}?since=0&result=1").get_json()
        if j["state"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert j["state"] == "done", j.get("error")
    stages = [e["stage"] for e in j["events"]]
    assert stages[0] == "validate" and "phase_done" in stages and stages[-1] == "done"
    phases_done = [e["phase"] for e in j["events"] if e["stage"] == "phase_done"]
    assert phases_done == [1, 2, 3, 4, 5, 6] and all(e["ms"] >= 0 for e in j["events"] if e["stage"] == "phase_done")
    res = j["result"]; b = res["batches"]["09002"]
    assert b["current_phase"] == 6 and b["prediction"]["ph"]["value"] is not None and res["upload_id"]
    # synthetic sample must not calibrate
    hist = client.get("/api/history").get_json()
    assert hist["stats"]["n_batches"] == 1 and hist["uploads"][0]["batches"][0]["use_for_calibration"] == 0
    # enter an actual -> re-evaluated, stored, still excluded from calibration
    r2 = client.post(f"/api/history/{res['upload_id']}/09002/actual", json={"ph": 9.7, "sg": 1.62}).get_json()
    assert r2["ok"] and r2["batches"]["09002"]["actual"]["ph"] == 9.7 and r2["batches"]["09002"]["evaluation"]["ph"]["by_phase"]
    assert client.get("/api/calibration").get_json()["calibration"]["ph"]["n"] == 0
    # bad upload
    bad = client.post("/api/analyze", data={"file": (pathlib.Path(__file__).open("rb"), "test.py")}, content_type="multipart/form-data")
    assert bad.status_code == 400
    assert client.delete(f"/api/history/{res['upload_id']}").get_json()["ok"]

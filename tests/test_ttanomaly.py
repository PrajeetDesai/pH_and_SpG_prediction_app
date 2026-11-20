"""time / quality anomaly tables (cdc_twin/ttanomaly.py)."""
import io, pathlib, sys, zipfile
import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin import ttanomaly as tta   # noqa: E402
from cdc_twin.ingest import read_zip    # noqa: E402

T = "Aug 20th, 2026 at {}"


def ev(code, t, inst, up="SORBITOL", op="ADD Sorbitol", pid="AGT", seq=[0]):
    seq[0] += 1
    return {"Code": code, "DateTimeUTC": T.format(t), "UnitProcedure_ID": up, "Operation_ID": op, "Phase_ID": pid, "Phase_Instance_ID": inst, "TwinThreadId": seq[0]}


DETAIL = pd.DataFrame([
    # a unit procedure waits 30 min for its unit
    ev(221, "04:00", "A1", "SLS", "SLS", "Alloc Process"), ev(222, "04:30", "A1", "SLS", "SLS", "Alloc Process"),
    # agitation: 04:37 -> 05:45 = 68 min, of which 5 min in HELD
    ev(226, "04:37", "P1"), ev(227, "04:37", "P1"), ev(228, "04:37", "P1"), ev(230, "05:00", "P1"), ev(231, "05:05", "P1"), ev(234, "05:45", "P1"), ev(235, "05:45", "P1"),
    # two manual bag additions; the second waits 2 min for the operator, runs 1 min and waits 1 min for the exit acknowledge
    ev(223, "04:39", "M1", op="MAN ADD SORBITOL", pid="MAN"), ev(224, "04:39", "M1", op="MAN ADD SORBITOL", pid="MAN"), ev(227, "04:39", "M1", op="MAN ADD SORBITOL", pid="MAN"),
    ev(234, "04:40", "M1", op="MAN ADD SORBITOL", pid="MAN"),
    ev(223, "04:40", "M2", op="MAN ADD SORBITOL", pid="MAN"), ev(224, "04:42", "M2", op="MAN ADD SORBITOL", pid="MAN"), ev(227, "04:42", "M2", op="MAN ADD SORBITOL", pid="MAN"),
    ev(245, "04:43", "M2", op="MAN ADD SORBITOL", pid="MAN"), ev(246, "04:44", "M2", op="MAN ADD SORBITOL", pid="MAN"), ev(235, "04:44", "M2", op="MAN ADD SORBITOL", pid="MAN"),
    # still running: no Done / Reset yet
    ev(227, "05:50", "R1", op="SRB MIXING TIME", pid="TIM"),
])
IN = pd.DataFrame([
    {"Phase_Instance_ID": "M1", "UnitProcedure_ID": "SORBITOL", "Operation_ID": "MAN ADD SORBITOL", "Phase_ID": "MAN", "Material_ID": "M02973", "Material_Name": "SODIUM BICARBONATE",
     "UnitOfMeasure": "Kg", "Actual_Qty": "13.05", "Target_Qty": "13.0", "DateTimeUTC": T.format("04:40")},
    # the second bag came from two lots: 6.0 + 7.3 kg
    {"Phase_Instance_ID": "M2", "UnitProcedure_ID": "SORBITOL", "Operation_ID": "MAN ADD SORBITOL", "Phase_ID": "MAN", "Material_ID": "M02973", "Material_Name": "SODIUM BICARBONATE",
     "UnitOfMeasure": "Kg", "Actual_Qty": "6.0", "Target_Qty": "13.0", "DateTimeUTC": T.format("04:43")},
    {"Phase_Instance_ID": "M2", "UnitProcedure_ID": "SORBITOL", "Operation_ID": "MAN ADD SORBITOL", "Phase_ID": "MAN", "Material_ID": "M02973", "Material_Name": "SODIUM BICARBONATE",
     "UnitOfMeasure": "Kg", "Actual_Qty": "7.3", "Target_Qty": "13.0", "DateTimeUTC": T.format("04:44")},
])
PROCESS = pd.DataFrame([
    {"Phase_Instance_ID": "M1", "UnitProcedure_ID": "SORBITOL", "Operation_ID": "MAN ADD SORBITOL", "Phase_ID": "MAN", "Parameter_ID": "QTY2", "Actual_Value": "13.0", "Target_Value": "13.0",
     "UnitOfMeasure": "Kg", "DateTimeUTC": T.format("04:40")},
])
K1, K2 = "SORBITOL|MAN ADD SORBITOL|MAN / SODIUM BICARBONATE", "SORBITOL|MAN ADD SORBITOL|MAN.2 / SODIUM BICARBONATE"
BASE = {"n_batches": 10, "default_train": "INOCM3", "trains": {"INOCM3": {"n_batches": 10, "units": {"SORBITOL": "Sorbitol Weigh Tank T-331", "SLS": "Liquid SLS Weigh Tank T-348"},
        "quality": {f"{K1}|M02973.IN.ACTUAL|MATERIAL": {"ideal": 13.04, "target": 13.0, "lo_off": 0.1, "hi_off": 0.1, "uom": "Kg"},
                    f"{K2}|M02973.IN.ACTUAL|MATERIAL": {"ideal": 13.04, "target": 13.0, "lo_off": 0.1, "hi_off": 0.2, "uom": "Kg"},
                    f"{K1}|M02973 QTY2.ACTUAL|VALUE": {"ideal": 13.0, "target": 13.0, "lo_off": None, "hi_off": 1.0, "uom": "Kg"}},
        "time": {"SORBITOL|ADD SORBITOL|AGT|RUN TIME": {"ideal": 53.0, "limit": 20.0, "src": "plant"},
                 "SORBITOL|ADD SORBITOL|AGT|HOLD TIME": {"ideal": 1.0, "limit": 16.0, "src": "plant"},
                 f"{K2}|HOLD TIME": {"ideal": 0.5, "limit": 2.0, "src": "estimated"},
                 f"{K2}|RUN TIME": {"ideal": 0.4, "limit": 2.0, "src": "plant"},
                 "SLS|SLS|ALLOC PROCESS|ALLOCATE TIME": {"ideal": 12.0, "limit": 12.0, "src": "plant"}}}}}


def test_phase_instances_run_hold_allocate_and_labels():
    inst = tta.phase_instances(DETAIL, IN, PROCESS).set_index("inst")
    assert inst.loc["A1", "alloc"] == 30
    assert inst.loc["P1", "run"] == 63 and inst.loc["P1", "hold"] == 5           # 68 min from start to done, 5 of them held
    assert inst.loc["M2", "run"] == 1 and inst.loc["M2", "hold"] == 3            # 4 min in all: 2 + 1 waiting for the operator
    assert inst.loc["M1", "plabel"] == "MAN / SODIUM BICARBONATE" and inst.loc["M2", "plabel"] == "MAN.2 / SODIUM BICARBONATE"
    assert not inst.loc["R1", "done"]


def test_quality_score_formula_and_sides():
    assert tta.quality_score(1103.0, 1099.85, 6.15, 6.15) == pytest.approx(51.2, abs=0.1)   # The plant system shows 51 for this real row
    assert tta.quality_score(13.3, 13.0, 0.1, 0.2) == 150.0 and tta.quality_score(12.95, 13.0, 0.1, 0.2) == 50.0
    assert tta.quality_score(12.0, 13.0, None, 0.2) == 0.0            # no capability limit on that side: the plant system scores 0
    assert tta.quality_score(float("nan"), 13.0, 0.1, 0.1) is None


def test_analyze_builds_both_tables():
    res = tta.analyze({"in": IN, "process": PROCESS, "detail": DETAIL, "train": "INOCM3"}, BASE)
    q = {(r["phase"], r["property"]): r for r in res["quality"]}
    lots = q[("MAN.2 / SODIUM BICARBONATE", "M02973.In.Actual")]
    assert lots["value"] == 13.3 and lots["score"] == 150.0 and lots["level"] == "anomaly" and lots["unit"] == "Sorbitol Weigh Tank T-331"   # 6.0 + 7.3 kg, summed
    assert q[("MAN / SODIUM BICARBONATE", "M02973.In.Actual")]["score"] == 50.0 and q[("MAN / SODIUM BICARBONATE", "M02973.In.Actual")]["level"] == "watch"
    assert q[("MAN / SODIUM BICARBONATE", "M02973 QTY2.Actual")]["score"] == 0.0
    assert res["quality"][0]["score"] == 150.0 and res["summary"]["quality"] == {"n_rows": 3, "n_anomaly": 1, "n_watch": 1, "n_scale": 0, "max_score": 150.0}
    t = {(r["phase"], r["metric"]): r for r in res["time"]}
    assert t[("Alloc Process", "Allocate Time")]["score"] == 150.0 and t[("Alloc Process", "Allocate Time")]["level"] == "anomaly"      # 30 min against 12 + 12
    assert t[("AGT", "Run Time")]["value"] == 63 and t[("AGT", "Run Time")]["score"] == 50.0 and t[("AGT", "Run Time")]["level"] == "watch"
    assert t[("AGT", "Hold Time")]["diff"] == 4 and t[("AGT", "Hold Time")]["level"] == "ok" and t[("AGT", "Run Time")]["step"] == 1
    hold = t[("MAN.2 / SODIUM BICARBONATE", "Hold Time")]
    assert hold["score"] == 125.0 and hold["level"] == "anomaly" and hold["estimated"] is True
    assert ("MAN.2 / SODIUM BICARBONATE", "Run Time") not in t         # 1 min against 0.4: under a minute slower is not listed
    assert not any(r["phase"] == "TIM" for r in res["time"])           # a step that is still running has no time yet


def test_minute_resolution_guard_and_fallbacks():
    base = {"default_train": "INOCM3", "trains": {"INOCM3": {"units": {}, "quality": {}, "time": {"SORBITOL|ADD SORBITOL|AGT|HOLD TIME": {"ideal": 4.0, "limit": 0.5, "src": "plant"}}}}}
    res = tta.analyze({"detail": DETAIL, "train": "SOME OTHER TRAIN"}, base)
    row = res["time"][0]
    assert row["score"] == 200.0 and row["level"] == "ok"               # 1 min over: below what minute stamps can prove
    assert res["train_matched"] is False and res["baseline_train"] == "INOCM3" and res["has"] == {"quality": False, "time": True}
    assert tta.analyze(None, BASE) is None and tta.analyze({"train": "INOCM3"}, BASE) is None and tta.analyze({"detail": DETAIL}, None) is None


def test_quality_table_without_event_log_and_step_mapping():
    res = tta.analyze({"in": IN, "process": PROCESS, "train": "INOCM3"}, BASE)
    assert len(res["quality"]) == 3 and res["time"] == [] and res["has"]["time"] is False
    assert tta.step_of("LIYUAN MIXER", "CHALK TO LIYUAN", "XFR.3") == 12 and tta.step_of("LIYUAN MIXER", "CHALK TO LIYUAN", "XFR.2") == 9
    assert tta.step_of("GEL TANK", "GEL COOKING") == 6 and tta.step_of("flavor", "anything") == 13 and tta.step_of("UNKNOWN", "X") is None


def test_raw_tables_travel_through_the_zip_reader():
    def csv(df):
        return df.to_csv(index=False).encode()
    batch = pd.DataFrame([{"Batch_Log_ID": "X", "Batch_ID": "09999", "Train_ID": "INOCM3", "Lot_ID": "L1"}])
    inn = IN.assign(Batch_Log_ID="X", DateTime=IN["DateTimeUTC"], UnitOrConnection="M3331", Material_Parameter="QTY", Phase_Label="14")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Batch Raw Details-Batch-data.csv", csv(batch)); z.writestr("Batch Raw Details-In-data.csv", csv(inn))
        z.writestr("Batch Raw Details-Detail-data.csv", csv(DETAIL.assign(Batch_Log_ID="X", Description="", UnitOrConnection="M3331")))
    res = read_zip(buf.getvalue())
    raw = res.raw[res.batch_ids[0]]
    assert raw["train"] == "INOCM3" and len(raw["detail"]) == len(DETAIL) and len(raw["in"]) == 3
    assert any(f["name"].startswith("Batch Raw Details-Detail") and f["status"] == "parsed" for f in res.files)
    out = tta.analyze(raw, BASE)
    assert out["summary"]["time"]["n_anomaly"] == 2 and out["summary"]["quality"]["n_anomaly"] == 1

import pathlib, sys
import pytest
import pandas as pd
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin.predict import Engine
from cdc_twin.knowledge import TOTAL_TARGET_MIN, MASTER_RECIPE_STEPS

def test_batch_process_timings():
    engine = Engine(ROOT / "models")
    ref_csv = ROOT / "data" / "reference" / "batch_04267_steps.csv"
    if not ref_csv.exists():
        pytest.skip("Reference CSV not found")

    res = engine.analyze_upload(ref_csv, filename="batch_04267_steps.csv")
    assert res["ok"] is True
    assert len(res["batch_ids"]) >= 1

    bid = res["batch_ids"][0]
    b = res["batches"][bid]

    # Verify timing schedule components are present
    assert "phase_timings" in b
    assert "process_timings" in b
    assert "timing_summary" in b

    # Verify phase_timings has 14 phases
    pt = b["phase_timings"]
    assert len(pt) == 14
    for p in pt:
        assert "phase" in p
        assert 1 <= p["phase"] <= 14
        assert "name" in p
        assert "stage" in p
        assert "target_min" in p
        assert "timing_status" in p
        assert p["timing_status"] in ("on_time", "delayed", "fast", "running", "pending", "skipped", "unknown")
        assert "timing_color" in p

    # Verify process_timings has records matched to master recipe
    st = b["process_timings"]
    assert len(st) >= 50
    for s in st:
        assert "step" in s
        assert "unit" in s
        assert "operation" in s
        assert "code" in s
        assert "description" in s
        assert "timing_status" in s

    # Verify timing_summary
    sm = b["timing_summary"]
    assert sm["total_target_min"] == TOTAL_TARGET_MIN
    assert sm["total_target_min"] == 295
    assert sm["total_actual_min"] is not None
    assert sm["total_steps"] == len(st)

    # Verify timing features in features dictionary
    f = b["features"]
    assert "p1_dissolution_dev_s" in f
    assert "p2_dissolution_dev_s" in f
    assert "p6_cook_dev_min" in f
    assert "p7_silicate_mix_dev_s" in f
    assert "p14_hold_dev_min" in f

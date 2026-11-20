"""
pytest -q tests/

Covers: ingest of the real batch, phase mapping, feature extraction, the no-leakage property, the physics
estimators against documented values, anomaly rules, the synthetic generator round-trip, truncation and the
end-to-end engine (if trained artifacts exist).
"""
import io, pathlib, sys, zipfile
import numpy as np
import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin.ingest import read_path, read_zip, parse_file, validate, map_columns   # noqa: E402
from cdc_twin.phase_mapping import map_phases, batch_status, records_through_phase   # noqa: E402
from cdc_twin.features import phase_feature_cache, features_through_phase, labels_from_records, feature_names_for_phase  # noqa: E402
from cdc_twin.physics import rho_ideal_from_masses, sg_from_air, ph_prior   # noqa: E402
from cdc_twin.anomaly import process_anomalies, quality_anomalies, time_anomalies   # noqa: E402
from cdc_twin.synth import build_batch, write_batch_xlsx, truncate_at_phase   # noqa: E402

REAL = ROOT / "data" / "reference" / "batch_04267_steps.xlsx"


@pytest.fixture(scope="module")
def real():
    res = read_path(REAL)
    m, notes = map_phases(res.records)
    return res, m, notes


def test_real_batch_ingest(real):
    res, m, notes = real
    assert res.batch_ids == ["04267"]
    assert len(res.records) == 138
    assert not [i for i in res.issues if i.severity == "error"]
    assert notes == []


def test_real_batch_phase_mapping(real):
    _, m, _ = real
    assert m["phase"].notna().all()
    counts = m[~m["is_side_prep"]].groupby("phase").size().to_dict()
    assert {int(k): v for k, v in counts.items()} == {1: 8, 2: 21, 3: 4, 4: 5, 5: 9, 6: 8, 7: 8, 8: 8, 9: 12, 10: 8, 11: 5, 12: 4, 13: 5, 14: 8}
    st = batch_status(m)
    assert st["current_phase"] == 14 and st["complete"] and st["progress_pct"] == 100.0


def test_real_batch_features_and_labels(real):
    _, m, _ = real
    f = features_through_phase(m, 14)
    assert abs(f["p7_silicate_kg"] - 51.56) < 1e-9
    assert abs(f["p14_wav_actual_mmhg"] - (-695.64)) < 1e-9
    assert abs(f["p11_wac_temp_c"] - 49.87) < 1e-9
    assert abs(f["p1_sorbitol_kg"] - 1102.5) < 1e-9          # 'Actual 2' substituted for the implausible 558.5 reading
    assert abs(f["p9_pcc_total_kg"] - 1093.0) < 1e-9          # weigh-tank value is primary
    assert abs(f["p9_pcc_mixer_kg"] - 1154.0) < 1e-9
    lab = labels_from_records(m)
    assert lab == {"ph": 9.78, "sg": 1.62}
    assert "ph" not in feature_names_for_phase(14) and "sg" not in feature_names_for_phase(14)


def test_no_leakage_from_future_phases(real):
    """Features through phase k must be identical whether or not later-phase records exist."""
    _, m, _ = real
    full = phase_feature_cache(m)
    for k in (3, 6, 7, 9, 11, 13):
        trunc = m[m["phase"] <= k]
        f_full = features_through_phase(m, k, full)
        f_trunc = features_through_phase(trunc, k)
        for name in feature_names_for_phase(k):
            a, b = f_full.get(name, np.nan), f_trunc.get(name, np.nan)
            assert (np.isnan(a) and np.isnan(b)) or abs(a - b) < 1e-9, (k, name, a, b)
        # and nothing from a later phase is present
        assert not any(n.startswith(f"p{k + 1}_") for n in f_trunc)


def test_physics_matches_documented_values():
    rho, d = rho_ideal_from_masses({})
    assert 1.6185 <= rho <= 1.6215                 # [PDF] 3.2 documented air-free density range
    assert abs(d["total_mass_kg"] - 5226) < 1.0
    assert abs(sg_from_air(rho, 0.006) - (rho - 0.010)) < 0.0005   # 0.6 % air -> -0.010 g/cc
    assert abs(sg_from_air(rho, 0.025) - 1.579) < 0.001            # 2.5 % air -> 1.579
    assert ph_prior(52.0)["ph"] == 9.65
    assert abs(ph_prior(51.0)["ph"] - 9.568) < 1e-6                # -0.082 per kg


def test_anomaly_rules_fire():
    f = {"p11_wac_temp_c": 53.0, "p11_wav_mmhg": -500.0, "p7_silicate_kg": 49.0, "p14_hold_min": 8.0, "p14_wav_actual_mmhg": -690.0,
         "p6_cook_gate_c": 61.0, "p6_cook_hold_min": 20.0, "mass_flag_count": 0}
    an = process_anomalies(f, 14, [])
    vars_ = {(a["variable"], a["severity"]) for a in an}
    assert ("p11_wac_temp_c", "critical") in vars_ and ("p11_wav_mmhg", "critical") in vars_
    assert ("p7_silicate_kg", "critical") in vars_ and ("p14_hold_min", "critical") in vars_ and ("p14_wav_actual_mmhg", "critical") in vars_
    q = quality_anomalies(f, 14, {"ph": {"value": 8.9, "lo": 8.8, "hi": 9.0}, "sg": {"value": 1.60, "lo": 1.59, "hi": 1.61}})
    assert any(a["variable"] == "predicted_ph" and a["severity"] == "critical" for a in q)
    assert any(a["variable"] == "p14_deaeration" for a in q)
    t = time_anomalies({"p4_gate_time_min": 50.0, "p4_duration_min": 50.0}, 4, [], {"phases": []})
    assert any(a["variable"] == "p4_gate_time_min" for a in t)


def test_synthetic_roundtrip_and_truncation():
    df, meta = build_batch(123, "00123", pd.Timestamp("2026-01-01 08:00"), "LOT1")
    assert len(df) == 138
    raw = write_batch_xlsx(df, "00123", "LOT1")
    res = parse_file(raw, "Batch_00123_Timings.xlsx"); validate(res)
    assert res.batch_ids == ["00123"]
    m, notes = map_phases(res.records)
    assert notes == [] and m["phase"].notna().all()
    lab = labels_from_records(m)
    assert lab["ph"] == meta["ph"] and abs(lab["sg"] - meta["sg"]) < 1e-9
    # truncated export: no PHC/SPG, current phase correct, still-running records have no end time
    tr = truncate_at_phase(df, 9, pd.Series(m["phase"].values, index=df.index))
    res2 = parse_file(write_batch_xlsx(tr, "00123", "LOT1"), "x.xlsx")
    m2, _ = map_phases(res2.records)
    st = batch_status(m2)
    assert st["current_phase"] == 9 and not st["complete"] and 0 < st["progress_pct"] < 100
    assert np.isnan(labels_from_records(m2)["ph"])
    assert m2["end_time"].isna().any()


def test_zip_validation_rejects_bad_members():
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        zf.writestr("../evil.csv", "a,b\n1,2")
    with pytest.raises(ValueError):
        read_zip(bio.getvalue())
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        zf.writestr("readme.txt", "nothing here")
    res = read_zip(bio.getvalue())
    assert res.records.empty and any(i.code == "NO_DATA" for i in res.issues)


def test_column_mapping_aliases():
    mp, un = map_columns(["Batch ID", "Unit Code", "Procedure", "Start Time", "End Time", "Target", "Actual", "UOM", "Mystery"])
    assert mp["batch_id"] == "Batch ID" and mp["procedure"] == "Procedure" and mp["actual"] == "Actual"
    assert un == ["Mystery"]


@pytest.mark.skipif(not (ROOT / "models" / "cdc_models.joblib").exists(), reason="train first")
def test_engine_end_to_end():
    from cdc_twin.predict import Engine, to_json
    eng = Engine(ROOT / "models")
    r = eng.analyze_upload(ROOT / "data" / "sample_upload" / "sample_real_batch_04267.zip", "x.zip")
    assert r["ok"] and r["batch_ids"] == ["04267"]
    b = r["batches"]["04267"]
    assert b["current_phase"] == 14 and b["prediction"]["ph"]["value"] is not None
    assert len(b["timeline"]) == 14 and b["evaluation"]["ph"]["actual"] == 9.78
    to_json(r)   # must be serialisable without NaN
    r2 = eng.analyze_upload(ROOT / "data" / "sample_upload" / "sample_in_progress_phase6.zip", "y.zip")
    b2 = next(iter(r2["batches"].values()))
    assert b2["current_phase"] == 6 and b2["actual"]["ph"] is None and b2["prediction"]["ph"]["value"] is not None

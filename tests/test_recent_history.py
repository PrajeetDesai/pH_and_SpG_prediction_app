"""Recent plant-history inputs: only earlier batches, never the batch itself, each batch once, ids matched loosely."""
import pathlib, sys
import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin.features import (recent_history_context, add_recent_history, norm_batch_id, train_code,   # noqa: E402
                               CONTEXT_FEATURES, RECENT_MAX_AGE_DAYS)

T0 = pd.Timestamp("2026-08-01 06:00")


def _h(i, ph, sg=1.62, hours=0):
    return {"batch_id": f"{4000 + i:05d}", "batch_start": T0 + pd.Timedelta(hours=hours), "ph": ph, "sg": sg}


def test_ids_match_loosely():
    assert norm_batch_id("04267") == norm_batch_id("4267") == norm_batch_id(4267) == norm_batch_id("4267.0") == "4267"
    assert norm_batch_id("26080717-04267") == "26080717-04267"


def test_only_earlier_batches_and_never_itself():
    hist = [_h(1, 9.60, hours=0), _h(2, 9.70, hours=2), _h(3, 9.90, hours=4)]
    c = recent_history_context(hist, T0 + pd.Timedelta(hours=3), exclude_batch_id="4003")
    assert c["prev_ph_last"] == 9.70 and c["n_used"] == 2          # batch 4003 started later -> not used
    c = recent_history_context(hist, T0 + pd.Timedelta(hours=5), exclude_batch_id="04003")
    assert c["prev_ph_last"] == 9.70                                # its own result is never an input
    assert abs(c["prev_gap_h"] - 3.0) < 1e-9
    c = recent_history_context(hist, T0 + pd.Timedelta(hours=60))
    assert c["prev_gap_h"] == 24.0                                  # capped: no extrapolation on long gaps


def test_each_batch_counts_once_and_bad_labels_ignored():
    hist = [_h(1, 9.60), dict(_h(1, 9.60), batch_id="4001"), _h(2, 0.0, hours=1), _h(3, 9.80, hours=2)]
    c = recent_history_context(hist, T0 + pd.Timedelta(hours=5))
    assert c["n_used"] == 3                                          # '04001' and '4001' are one batch
    assert c["prev_ph_mean5"] == np.mean([9.60, 9.80])               # the pH 0.0 record is a recording error


def test_nothing_known_gives_nan():
    c = recent_history_context([_h(1, 9.6)], T0 + pd.Timedelta(days=RECENT_MAX_AGE_DAYS + 2))
    assert all(np.isnan(c[f]) for f in CONTEXT_FEATURES)
    assert all(np.isnan(v) for k, v in recent_history_context([], T0).items() if k in CONTEXT_FEATURES)


def test_training_context_equals_live_context():
    ft = pd.DataFrame([{"batch_id": f"{4000 + i:05d}", "phase": 14, "start_time": T0 + pd.Timedelta(hours=i), "ph": 9.6 + 0.01 * i, "sg": 1.62}
                       for i in range(8)])
    ft = add_recent_history(ft)
    hist = [{"batch_id": r.batch_id, "batch_start": r.start_time, "ph": r.ph, "sg": r.sg} for r in ft.itertuples()]
    live = recent_history_context(hist, ft.start_time.iloc[5], exclude_batch_id=ft.batch_id.iloc[5])
    for f in CONTEXT_FEATURES:
        assert abs(ft[f].iloc[5] - live[f]) < 1e-12, f
    assert np.isnan(ft["prev_ph_last"].iloc[0])                      # the first batch has no history


def test_train_code():
    assert train_code("INOCM1") == 1.0 and train_code(" inocm3 ") == 0.0
    assert np.isnan(train_code("INOCM9")) and np.isnan(train_code(None))

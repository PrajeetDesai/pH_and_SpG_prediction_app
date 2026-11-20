"""
Adaptive plant calibration.

The trained model carries whatever bias its training data had (for the shipped demo: synthetic data).  Each time
a *real* batch's final pH / SG becomes known (PHC/SPG records in the upload, or values entered on the dashboard)
its residual  actual - raw model prediction  is stored in the history.  The calibration layer turns those residuals
into

    offset  = sum(residuals) / (n + n0)          shrunk mean bias (n0 = 1 pseudo-batch at zero -> cautious with few batches)
    spread  = robust sd of the residuals (n >= 3) used to widen the interval when the model is over-confident

and applies them to every new prediction.  The batch being analysed is always excluded (leave-one-out), so a
batch never calibrates itself.  Synthetic sample batches are never used.  Everything is reported next to the raw
model value, so the correction is visible, not hidden.
"""
from __future__ import annotations
import numpy as np
from .features import norm_batch_id

N0 = 1.0
MIN_N_FOR_SPREAD = 3
MIN_SD = {"ph": 0.03, "sg": 0.0015}   # never shrink an interval below the measurement resolution


# ids of the batches the shipped models were trained on (set by predict.Engine from models/training_feature_table.csv)
TRAINED: frozenset = frozenset()


def set_trained(ids) -> None:
    """A batch the model was trained on has an in-sample residual, close to zero by construction. Counting it would pull the
    plant offset towards zero and hide the real bias on new batches, so compute() leaves such batches out."""
    global TRAINED
    TRAINED = frozenset(norm_batch_id(i) for i in ids)


def dedupe(rows: list) -> list:
    """One residual per batch id: the same batch uploaded twice (or re-evaluated) must not count twice.
    Rows are expected oldest-first; the most recent row that carries an actual value wins, and a row
    analysed at a later phase wins over an earlier one (the raw prediction at phase 14 is the one to calibrate on)."""
    best: dict[str, dict] = {}
    for r in rows:
        bid = str(r["batch_id"])
        prev = best.get(bid)
        if prev is None or (r.get("current_phase") or 0) >= (prev.get("current_phase") or 0):
            best[bid] = r
    return list(best.values())


def compute(rows: list, exclude_batch_id: str | None = None) -> dict:
    out = {}
    rows = dedupe(rows)
    n_all = len(rows)
    rows = [r for r in rows if norm_batch_id(r["batch_id"]) not in TRAINED]
    for t in ("ph", "sg"):
        res, used = [], []
        for r in rows:
            if exclude_batch_id is not None and str(r["batch_id"]) == str(exclude_batch_id):
                continue
            a, p = r.get(f"actual_{t}"), r.get(f"raw_pred_{t}")
            if a is None or p is None:
                continue
            res.append(float(a) - float(p)); used.append(r["batch_id"])
        n = len(res)
        if n == 0:
            out[t] = {"n": 0, "offset": 0.0, "sd": None, "batches": [], "residuals": []}
            continue
        arr = np.array(res)
        offset = float(arr.sum() / (n + N0))
        sd = None
        if n >= MIN_N_FOR_SPREAD:
            med = np.median(arr); mad = np.median(np.abs(arr - med))
            sd = float(max(1.4826 * mad, arr.std(ddof=1)))
        out[t] = {"n": n, "offset": round(offset, 4), "sd": None if sd is None else round(max(sd, MIN_SD[t]), 4),
                  "batches": used, "residuals": [round(x, 4) for x in res], "mean_residual": round(float(arr.mean()), 4)}
    out["excluded"] = exclude_batch_id
    out["trained_left_out"] = n_all - len(rows)      # batches the model was trained on: not used for the calibration
    out["basis"] = "offset = sum(actual - model) / (n + 1); interval widened to 1.645 x robust sd of residuals when n >= 3; leave-one-out"
    return out


def apply(pred: dict, cal: dict, target: str) -> dict:
    """Return a copy of the prediction with the calibration applied; the raw model values are kept under 'raw'."""
    if pred.get("value") is None or not cal or cal.get(target, {}).get("n", 0) == 0:
        pred = dict(pred); pred["calibration"] = {"applied": False, "n": 0}
        return pred
    c = cal[target]
    p = dict(pred)
    p["raw"] = {k: pred.get(k) for k in ("value", "lo", "hi", "lo50", "hi50")}
    off = c["offset"]
    p["value"] = round(pred["value"] + off, 4)
    for k in ("lo", "hi", "lo50", "hi50"):
        if pred.get(k) is not None:
            p[k] = round(pred[k] + off, 4)
    if c.get("sd"):
        half = 1.645 * c["sd"]
        if p["hi"] - p["lo"] < 2 * half:
            p["lo"] = round(p["value"] - half, 4); p["hi"] = round(p["value"] + half, 4)
            p["interval"] = f"90 % (plant residual spread, n={c['n']})"
    p["calibration"] = {"applied": True, "n": c["n"], "offset": off, "sd": c.get("sd"), "batches": c["batches"]}
    return p

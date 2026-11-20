"""
Golden Batch reference envelope.

For every feature (phase-specific KPPs, masses, operative durations, cumulative/physics variables) the envelope
stores robust statistics computed over the historical batches that are considered "good" (final pH and SG inside
spec) plus, separately, the documented operating band from the source documents.  The two are never merged:
  * 'statistical' envelope  -> median, robust sd (1.4826*MAD), P05/P25/P75/P95, min/max, n
  * 'documented' band       -> from knowledge.py / features.FEATURE_DOC with its source
A live batch is compared feature-by-feature at the same process stage and gets a robust z-score, a percentile
position and a severity that distinguishes "statistically unusual" from "documented limit breached".
"""
from __future__ import annotations
import json, pathlib
import numpy as np
import pandas as pd

from .features import FEATURE_DOC, feature_names_for_phase
from .knowledge import CQA, PHASES

_DOC = {d["feature"]: d for d in FEATURE_DOC}


def _good(ft: pd.DataFrame) -> pd.Series:
    lo_p, hi_p = CQA["ph"]["release_spec"]
    lo_s, hi_s = max(CQA["sg"]["release_spec"][0], CQA["sg"]["qa_spec"][0]), min(CQA["sg"]["release_spec"][1], CQA["sg"]["qa_spec"][1])
    ok = pd.Series(True, index=ft.index)
    if "ph" in ft:
        ok &= ft["ph"].isna() | ft["ph"].between(lo_p, hi_p)
    if "sg" in ft:
        ok &= ft["sg"].isna() | ft["sg"].between(lo_s, hi_s)
    return ok


def build_envelope(ft: pd.DataFrame, min_batches: int = 8, good_only: bool = True) -> dict:
    """ft: feature table from features.feature_table (rows = batch x phase).  Uses the most complete row per batch."""
    last = ft.sort_values("phase").groupby("batch_id").tail(1)
    if good_only:
        last = last[_good(last)]
    env = {"n_batches": int(len(last)), "good_only": good_only, "features": {}, "phase_duration_median_min": {},
           "source_note": "statistical envelope from historical batches; documented bands from the source documents"}
    good_ids = set(last["batch_id"])
    ft_good = ft[ft["batch_id"].isin(good_ids)]

    def stats(x):
        x = pd.to_numeric(x, errors="coerce").dropna()
        if len(x) < min_batches:
            return {"n": int(len(x)), "insufficient": True}
        med = float(x.median()); mad = float((x - med).abs().median())
        rsd = 1.4826 * mad if mad > 0 else float(x.std(ddof=1)) if len(x) > 1 else 0.0
        return dict(n=int(len(x)), median=med, mean=float(x.mean()), std=float(x.std(ddof=1)) if len(x) > 1 else 0.0,
                    robust_sd=float(rsd), p05=float(x.quantile(0.05)), p25=float(x.quantile(0.25)), p75=float(x.quantile(0.75)),
                    p95=float(x.quantile(0.95)), p01=float(x.quantile(0.01)), p99=float(x.quantile(0.99)), min=float(x.min()), max=float(x.max()))

    for name in feature_names_for_phase(14):
        if name not in last:
            continue
        d = _DOC.get(name, {})
        rec = {"phase": d.get("phase"), "unit": d.get("unit"), "description": d.get("description"),
               "documented_band": d.get("band"), "source": d.get("source")}
        if d.get("phase") == 0:
            # cumulative / physics variables evolve with the phase -> one reference per phase k
            rec["by_phase"] = {str(k): stats(ft_good.loc[ft_good["phase"] == k, name]) for k in range(1, 15) if (ft_good["phase"] == k).any()}
            rec.update(stats(last[name]))
        else:
            rec.update(stats(last[name]))
        env["features"][name] = rec
    for p in PHASES:
        n = p["n"]; col = f"p{n}_duration_min"
        if col in last and last[col].notna().sum() >= min_batches:
            env["phase_duration_median_min"][str(n)] = float(last[col].median())
    # reference eps_air for the physics-only SG estimate (entrained air implied by good batches)
    if "sg" in last and "rho_ideal_proj" in last:
        eps = 1 - last["sg"] / last["rho_ideal_proj"]
        eps = eps.dropna()
        env["eps_air_reference"] = {"median": float(eps.median()), "p05": float(eps.quantile(0.05)), "p95": float(eps.quantile(0.95)), "n": int(len(eps))} if len(eps) else None
    if "ph" in last:
        ph = last["ph"].dropna()
        env["ph_reference"] = {"median": float(ph.median()), "p05": float(ph.quantile(0.05)), "p95": float(ph.quantile(0.95)), "n": int(len(ph))} if len(ph) else None
    return env


def compare(features: dict, env: dict, phase_k: int) -> list:
    """Compare one batch's features (through phase k) with the envelope.  Returns a list sorted by |z| desc."""
    out = []
    for name in feature_names_for_phase(phase_k):
        if name not in features:
            continue
        v = features[name]
        rec = env["features"].get(name)
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        row = {"feature": name, "phase": _DOC[name]["phase"] or phase_k, "unit": _DOC[name]["unit"], "description": _DOC[name]["description"],
               "value": float(v), "documented_band": _DOC[name]["band"], "source": _DOC[name]["source"]}
        # documented band status
        band = _DOC[name]["band"]
        row["band_status"] = "n/a"
        if band:
            lo, hi = band
            if (lo is not None and v < lo) or (hi is not None and v > hi):
                row["band_status"] = "outside"
            else:
                row["band_status"] = "inside"
        # statistical status (phase-specific reference for cumulative variables)
        if rec and rec.get("by_phase"):
            rec = rec["by_phase"].get(str(phase_k), rec)
        if rec and not rec.get("insufficient"):
            med, rsd = rec["median"], rec["robust_sd"]
            z = (v - med) / rsd if rsd > 1e-9 else (0.0 if abs(v - med) < 1e-9 else np.sign(v - med) * 10.0)
            z = float(np.clip(z, -25, 25))
            row.update(median=med, robust_sd=rsd, p05=rec["p05"], p95=rec["p95"], p01=rec.get("p01"), p99=rec.get("p99"), z=float(z), n=rec["n"])
            inside = rec["p05"] <= v <= rec["p95"]
            row["pct_status"] = "inside P05-P95" if inside else ("above P95" if v > rec["p95"] else "below P05")
            # a robust-z alone over-flags skewed variables: outside the P05-P95 band is required for 'unusual'
            if inside:
                row["stat_severity"] = "normal"
            else:
                extreme = (rec.get("p01") is not None and (v < rec["p01"] or v > rec["p99"])) or abs(z) >= 3
                row["stat_severity"] = "outlier" if extreme else "unusual"
        else:
            row.update(z=None, stat_severity="no reference", pct_status="no reference")
        if row["band_status"] == "outside":
            row["severity"] = "limit breached"
        else:
            row["severity"] = row["stat_severity"]
        out.append(row)
    out.sort(key=lambda r: -(abs(r["z"]) if r["z"] is not None else 0))
    return out


def save(env: dict, path):
    pathlib.Path(path).write_text(json.dumps(env, indent=1, default=_json_default))


def load(path) -> dict:
    return json.loads(pathlib.Path(path).read_text())


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return float(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    return str(o)

"""
anomaly tables for one batch: Time anomalies and Quality anomalies.

The plant system shows, for every batch, two tables:

  Batch Quality Anomalies   unit, procedure, operation, phase, property, target, ideal, value, diff, score, capability
  Batch Time Anomalies      unit, procedure, operation, phase, metric (Run / Hold / Allocate Time), ideal, value, diff, score

This module rebuilds both tables from the raw export tables of a batch (Batch Raw Details-In, -Process, -Detail), using a
baseline learned from the plant's own MES exports (scripts/build_tt_baseline.py -> models/tt_baseline.json).

How the numbers are made (each rule was checked against the plant system's own tables of 283 real batches, see the baseline's
"validation" block):

  quality score = 100 * |value - target| / (capability limit on that side - target)       -> 100 = at the capability limit
  time score    = 100 * (value - ideal) / limit of that step                              -> only steps slower than ideal
  Run Time      = time from the first event of a phase to its Done/Reset, minus operator waits and held time
  Hold Time     = operator waits (entry / exit acknowledge) + time in the HELD state
  Allocate Time = time a unit procedure waited for its unit (Wait for Allocate -> Received Allocate)

The raw export carries whole minutes only, so a time value can differ from the plant system's by about a minute; a time row is
therefore called an anomaly (or "to watch") only when it is also at least MIN_ANOMALY_DIFF_MIN slower than ideal.

Nothing here touches the pH / SG prediction models.
"""
from __future__ import annotations
import json
import pathlib
import re

import numpy as np
import pandas as pd

ANOMALY_SCORE = 100          # at or beyond the limit
WATCH_SCORE = 50             # half-way to the limit: worth a look
MIN_ANOMALY_DIFF_MIN = 2.0   # the raw export has minute resolution
MIN_LIST_DIFF_MIN = 1.0

# (unit procedure, operation) -> production step 1..14 ("*" = any operation)
STEP_OF = {
    ("SORBITOL", "*"): 1, ("CP HOT WATER", "*"): 2, ("GUM DOSING", "*"): 3,
    ("GEL TANK", "GEL PREPARATION"): 4, ("GEL TANK", "GEL TANK"): 4, ("GEL TANK", "GUM WTR XFR"): 5, ("GEL TANK", "GEL COOKING"): 6,
    ("N-SILICATE", "*"): 7, ("N-SILICATE XFR", "*"): 7, ("WATER FLUSH", "*"): 7, ("GEL TANK", "WATER FLUSH"): 7,
    ("LIYUAN MIXER", "LIYUAN MIXER"): 8, ("GEL TO LI-YUAN", "*"): 8,
    ("ABS SILICA", "*"): 9, ("ABS PCC/RNCC", "PCC ADDITION"): 9, ("LIYUAN MIXER", "SILICA TO LIYUAN"): 9, ("LIYUAN MIXER", "CHALK TO LIYUAN"): 9,
    ("TIO2", "*"): 10, ("TIO2 FLUSH", "*"): 10, ("LIYUAN MIXER", "TIO2 TO LIYUAN"): 10,
    ("SLS", "*"): 11, ("LIYUAN MIXER", "SLS DOSING"): 11, ("ABS PCC/RNCC", "RNCC ADDITION"): 12,
    ("BENZYL ALCOHOL", "*"): 13, ("FLAVOR", "*"): 13, ("FLAVOR MIXING", "*"): 13, ("LIYUAN MIXER", "FLAVOR DOSING"): 13,
    ("LIYUAN MIXER", "FINAL MIXING"): 14, ("LIYUAN MIXER", "BATCH KRS CHECK"): 14, ("LIYUAN MIXER", "TRANSFER CREAM"): 14,
}

START_CODES, END_CODES = (226, 227, 228), (234, 235)
_ORD = re.compile(r"(\d+)(st|nd|rd|th),")


def step_of(up: str, op: str, plabel: str = "") -> int | None:
    u, o = str(up or "").strip().upper(), str(op or "").strip().upper()
    n = STEP_OF.get((u, o), STEP_OF.get((u, "*")))
    if (u, o) == ("LIYUAN MIXER", "CHALK TO LIYUAN") and re.search(r"\.(3|[4-9]|\d\d)\b", str(plabel)):
        return 12          # the third chalk transfer is the RNCC charge
    return n


def _col(df: pd.DataFrame, name: str) -> pd.Series:
    if df is None or name not in getattr(df, "columns", []):
        return pd.Series([""] * (0 if df is None else len(df)), index=None if df is None else df.index, dtype=object)
    return df[name].map(lambda v: "" if v is None or (isinstance(v, float) and np.isnan(v)) else str(v).strip())


def _num(v) -> float:
    try:
        if v is None:
            return np.nan
        s = str(v).replace(",", "").strip()
        return float(s) if s not in ("", "--", "nan", "None") else np.nan
    except (TypeError, ValueError):
        return np.nan


def parse_times(series: pd.Series) -> pd.Series:
    """'Aug 20th, 2026 at 04:30' (MES export) or any timestamp pandas understands."""
    s = series.astype(str).str.strip()
    t = pd.to_datetime(s.str.replace(_ORD, r"\1,", regex=True).str.replace(" at ", " ", regex=False), format="%b %d, %Y %H:%M", errors="coerce")
    if len(s) and t.notna().mean() < 0.5:
        t = pd.to_datetime(s, errors="coerce", utc=True).dt.tz_localize(None)
    return t


def _times(df: pd.DataFrame) -> pd.Series:
    for c in ("DateTimeUTC", "DateTime"):
        if c in df.columns:
            return parse_times(df[c])
    return pd.Series([pd.NaT] * len(df), index=df.index)


def _mins(a, b) -> float:
    return (b - a).total_seconds() / 60.0 if pd.notna(a) and pd.notna(b) else np.nan


# ----------------------------------------------------------------------------------------------
# phase instances (one row per executed phase) from the event log, or from the In / Process tables when there is no log
# ----------------------------------------------------------------------------------------------
def phase_instances(detail: pd.DataFrame | None, inn: pd.DataFrame | None = None, process: pd.DataFrame | None = None) -> pd.DataFrame:
    cols = ["inst", "up", "op", "pid", "first", "run", "hold", "alloc", "done", "mat", "mat_id", "k", "plabel", "KEY", "KEY1"]
    mat, mat_id = {}, {}
    if inn is not None and len(inn):
        ii = _col(inn, "Phase_Instance_ID")
        mat = dict(zip(ii, _col(inn, "Material_Name"))); mat_id = dict(zip(ii, _col(inn, "Material_ID")))
    rows = []
    if detail is not None and len(detail) and "Phase_Instance_ID" in detail.columns:
        d = pd.DataFrame({"inst": _col(detail, "Phase_Instance_ID"), "up": _col(detail, "UnitProcedure_ID"), "op": _col(detail, "Operation_ID"),
                          "pid": _col(detail, "Phase_ID"), "code": pd.to_numeric(_col(detail, "Code"), errors="coerce"), "t": _times(detail),
                          "seq": pd.to_numeric(_col(detail, "TwinThreadId"), errors="coerce") if "TwinThreadId" in detail.columns else np.arange(len(detail), dtype=float)})
        d = d[(d["inst"] != "") & d["t"].notna()]
        for inst, g in d.groupby("inst", sort=False):
            g = g.sort_values(["t", "seq"]); f = g.iloc[0]
            pick = lambda codes, how: (getattr(g.loc[g["code"].isin(codes), "t"], how)() if g["code"].isin(codes).any() else pd.NaT)   # noqa: E731
            first, end = g["t"].min(), pick(END_CODES, "max")
            held, h0 = 0.0, None
            for code, t in zip(g["code"], g["t"]):
                if code == 230 and h0 is None:
                    h0 = t
                elif code in (231, 228, 234, 235) and h0 is not None:
                    held += (t - h0).total_seconds() / 60.0; h0 = None
            ew = _mins(pick((223,), "min"), pick((224,), "max")); xw = _mins(pick((245,), "min"), pick((246,), "max"))
            ew = 0.0 if np.isnan(ew) else max(ew, 0.0); xw = 0.0 if np.isnan(xw) else max(xw, 0.0)
            total = _mins(first, end)
            rows.append(dict(inst=inst, up=f["up"], op=f["op"], pid=f["pid"], first=first, done=pd.notna(end),
                             run=np.nan if np.isnan(total) else max(total - ew - xw - held, 0.0), hold=ew + xw + held if pd.notna(end) else np.nan,
                             alloc=_mins(pick((221,), "min"), pick((222,), "max")), mat=mat.get(inst, ""), mat_id=mat_id.get(inst, "")))
    else:   # no event log: only the order of the phases is known (enough for the quality table)
        parts = []
        for df in (inn, process):
            if df is not None and len(df) and "Phase_Instance_ID" in df.columns:
                parts.append(pd.DataFrame({"inst": _col(df, "Phase_Instance_ID"), "up": _col(df, "UnitProcedure_ID"), "op": _col(df, "Operation_ID"),
                                           "pid": _col(df, "Phase_ID"), "t": _times(df)}))
        if parts:
            d = pd.concat(parts, ignore_index=True); d = d[d["inst"] != ""]
            for inst, g in d.groupby("inst", sort=False):
                f = g.iloc[0]
                rows.append(dict(inst=inst, up=f["up"], op=f["op"], pid=f["pid"], first=g["t"].min(), done=False, run=np.nan, hold=np.nan, alloc=np.nan,
                                 mat=mat.get(inst, ""), mat_id=mat_id.get(inst, "")))
    if not rows:
        return pd.DataFrame(columns=cols)
    out = pd.DataFrame(rows).sort_values(["first", "inst"], kind="stable").reset_index(drop=True)
    out["k"] = out.groupby(["up", "op", "pid"]).cumcount() + 1
    out["plabel"] = out["pid"] + np.where(out["k"] > 1, "." + out["k"].astype(str), "") + np.where(out["mat"] != "", " / " + out["mat"], "")
    out["KEY"] = out["up"].str.upper() + "|" + out["op"].str.upper() + "|" + out["plabel"].str.upper()
    # the same phase without its repeat number: used to add a charge that was made in several runs back together
    out["KEY1"] = out["up"].str.upper() + "|" + out["op"].str.upper() + "|" + (out["pid"] + np.where(out["mat"] != "", " / " + out["mat"], "")).str.upper()
    return out[cols]


# ----------------------------------------------------------------------------------------------
# raw (unscored) rows
# ----------------------------------------------------------------------------------------------
def raw_quality_rows(inn: pd.DataFrame | None, process: pd.DataFrame | None, inst: pd.DataFrame) -> list[dict]:
    """Every material charge (In table) and every parameter (Process table) as value / target, labelled the way the plant system labels them."""
    meta = {r.inst: r for r in inst.itertuples()} if len(inst) else {}
    rows = []
    if inn is not None and len(inn):
        ii, mid, uom = _col(inn, "Phase_Instance_ID"), _col(inn, "Material_ID"), _col(inn, "UnitOfMeasure")
        charges: dict = {}          # one phase can charge its material from several lots: the plant system shows the total
        for i, m, u, a, t in zip(ii, mid, uom, _col(inn, "Actual_Qty"), _col(inn, "Target_Qty")):
            if i not in meta or not m:
                continue
            c = charges.setdefault((i, m), {"value": 0.0, "n": 0, "target": np.nan, "uom": u})
            a, t = _num(a), _num(t)
            if not np.isnan(a):
                c["value"] += a; c["n"] += 1
            if not np.isnan(t):
                c["target"] = t if np.isnan(c["target"]) else max(c["target"], t)
        for (i, m), c in charges.items():
            r = meta[i]
            rows.append(dict(KEY=r.KEY, KEY1=r.KEY1, up=r.up, op=r.op, phase=r.plabel, property=f"{m}.In.Actual", metric="Material",
                             value=c["value"] if c["n"] else np.nan, target=c["target"], uom=c["uom"]))
    if process is not None and len(process):
        ii, par, uom = _col(process, "Phase_Instance_ID"), _col(process, "Parameter_ID"), _col(process, "UnitOfMeasure")
        for i, p, u, a, t in zip(ii, par, uom, _col(process, "Actual_Value"), _col(process, "Target_Value")):
            r = meta.get(i)
            if r is None or not p:
                continue
            rows.append(dict(KEY=r.KEY, KEY1=r.KEY1, up=r.up, op=r.op, phase=r.plabel, property=(f"{r.mat_id} " if r.mat_id else "") + f"{p}.Actual", metric="Value",
                             value=_num(a), target=_num(t), uom=u))
    return rows


def raw_time_rows(inst: pd.DataFrame) -> list[dict]:
    rows = []
    for r in inst.itertuples():
        if r.pid.lower().startswith("alloc"):
            if pd.notna(r.alloc):
                rows.append(dict(KEY=r.KEY, up=r.up, op=r.op, phase=r.plabel, metric="Allocate Time", value=float(r.alloc)))
            continue
        if r.done and pd.notna(r.run):
            rows.append(dict(KEY=r.KEY, KEY1=r.KEY1, up=r.up, op=r.op, phase=r.plabel, metric="Run Time", value=float(r.run)))
            rows.append(dict(KEY=r.KEY, KEY1=r.KEY1, up=r.up, op=r.op, phase=r.plabel, metric="Hold Time", value=float(r.hold)))
    return rows


# ----------------------------------------------------------------------------------------------
# scoring against the baseline
# ----------------------------------------------------------------------------------------------
def quality_score(value: float, target: float, lo_off, hi_off) -> float | None:
    """The plant system's score: where the value sits between the target (0) and the capability limit on that side (100)."""
    if value is None or target is None or np.isnan(value) or np.isnan(target):
        return None
    d = value - target
    off = hi_off if d >= 0 else lo_off
    if off is None or (isinstance(off, float) and np.isnan(off)) or off <= 0:
        return 0.0
    return round(100.0 * abs(d) / off, 1)


def _level(score, diff_min=None) -> str:
    if score is None:
        return "na"
    if diff_min is not None and diff_min < MIN_ANOMALY_DIFF_MIN:
        return "ok"            # under two minutes: not distinguishable from the rounding of the minute time stamps
    if score >= ANOMALY_SCORE:
        return "anomaly"
    return "watch" if score >= WATCH_SCORE else "ok"


def fold_repeats(rows: list[dict], known, key_of, addable=lambda r: True) -> list[dict]:
    """A charge is sometimes made in two runs of the same phase (a few kg first, the rest in a second run).  The plant's
    normal batch knows that phase only once, so the first run alone looks hugely short and the second run is not compared
    at all.  Runs the baseline does not know are therefore added to the first run of the same phase: amounts, targets and
    minutes are summed and the row is marked with the number of parts."""
    first = {}
    for r in rows:
        first.setdefault(key_of(r, r["KEY"]), r)
    out = []
    for r in rows:
        k, k1 = key_of(r, r["KEY"]), key_of(r, r.get("KEY1") or r["KEY"])
        head = first.get(k1)
        if k != k1 and k not in known and k1 in known and head is not None and head is not r and addable(r):
            if not np.isnan(r["value"]):
                head["value"] = r["value"] if np.isnan(head["value"]) else head["value"] + r["value"]
            t, ht = r.get("target"), head.get("target")
            if t is not None and ht is not None and not np.isnan(t) and not np.isnan(ht):
                head["target"] = ht + t
            head["parts"] = head.get("parts", 1) + 1
            continue
        out.append(r)
    return out


def mark_scale_readings(q_rows: list[dict]) -> None:
    """'QTY2' is the weigh-scale's own reading of a charge; '.In.Actual' is the amount the batch record says was charged.
    When the charge itself is normal but the scale reading is an anomaly (or negative, which no charge can be), the
    scale - not the recipe - is what is wrong: the row is given level 'scale' and is not counted as a quality anomaly."""
    by_key = {}
    for r in q_rows:
        m = re.match(r"(\S+)\.In\.Actual$", r["property"])
        if m:
            by_key.setdefault((r["procedure"], r["operation"], r["phase"], m.group(1)), r)
    for r in q_rows:
        m = re.match(r"(\S+) QTY2\.Actual$", r["property"])
        if not m or r["level"] != "anomaly":
            continue
        charge = by_key.get((r["procedure"], r["operation"], r["phase"], m.group(1)))
        if (r["value"] is not None and r["value"] < 0) or (charge is not None and charge["level"] in ("ok", "watch")):
            r["level"] = "scale"
            r["charge_value"] = None if charge is None else charge["value"]


def _r(v, d=3):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else round(float(v), d)


def analyze(tables: dict | None, baseline: dict | None) -> dict | None:
    """tables: {'in': df, 'process': df, 'detail': df, 'train': str}.  Returns the two tables with scores, or None when
    the upload has no raw export tables or no baseline has been built."""
    if not tables or not baseline:
        return None
    inn, process, detail = tables.get("in"), tables.get("process"), tables.get("detail")
    if (inn is None or not len(inn)) and (process is None or not len(process)) and (detail is None or not len(detail)):
        return None
    trains = baseline.get("trains") or {}
    train = str(tables.get("train") or "").strip()
    used = train if train in trains else (baseline.get("default_train") or (next(iter(trains)) if trains else None))
    b = trains.get(used) or {}
    units, qb, tb = b.get("units") or {}, b.get("quality") or {}, b.get("time") or {}
    inst = phase_instances(detail, inn, process)

    q_rows = []
    q_raw = fold_repeats(raw_quality_rows(inn, process, inst), qb, lambda r, k: f"{k}|{r['property']}|{r['metric']}".upper(),
                         addable=lambda r: r["metric"] == "Material" or r["property"].upper().endswith("QTY2.ACTUAL"))
    for r in q_raw:
        base = qb.get(f"{r['KEY']}|{r['property']}|{r['metric']}".upper())
        if base is None or np.isnan(r["value"]):
            continue
        target = r["target"] if not np.isnan(r["target"]) else _num(base.get("target"))
        score = quality_score(r["value"], target, base.get("lo_off"), base.get("hi_off"))
        if score is None:
            continue
        q_rows.append(dict(unit=units.get(r["up"].upper(), ""), procedure=r["up"], operation=r["op"], phase=r["phase"], property=r["property"], metric=r["metric"],
                           uom=r["uom"] or base.get("uom") or "", target=_r(target, 4), ideal=_r(_num(base.get("ideal")), 4), value=_r(r["value"], 4), diff=_r(r["value"] - target, 4),
                           score=score, lo=_r(target - base["lo_off"], 4) if base.get("lo_off") is not None else None,
                           hi=_r(target + base["hi_off"], 4) if base.get("hi_off") is not None else None,
                           level=_level(score), step=step_of(r["up"], r["op"], r["phase"]), parts=r.get("parts", 1)))
    mark_scale_readings(q_rows)
    q_rows.sort(key=lambda x: -x["score"])

    t_rows = []
    for r in fold_repeats(raw_time_rows(inst), tb, lambda r, k: f"{k}|{r['metric']}".upper()):
        base = tb.get(f"{r['KEY']}|{r['metric']}".upper())
        if base is None:
            continue
        ideal, limit = _num(base.get("ideal")), _num(base.get("limit"))
        diff = r["value"] - ideal
        if np.isnan(diff) or np.isnan(limit) or limit <= 0 or diff < MIN_LIST_DIFF_MIN:
            continue                                # The plant system lists only what ran slower than ideal
        score = round(100.0 * diff / limit, 1)
        if score < 1:
            continue
        t_rows.append(dict(unit=units.get(r["up"].upper(), ""), procedure=r["up"], operation=r["op"], phase=r["phase"], metric=r["metric"], ideal=_r(ideal, 1), value=_r(r["value"], 1),
                           diff=_r(diff, 1), limit=_r(limit, 1), score=score, level=_level(score, diff), estimated=base.get("src") != "plant",
                           step=step_of(r["up"], r["op"], r["phase"]), parts=r.get("parts", 1)))
    t_rows.sort(key=lambda x: -x["score"])

    def summary(rows):
        return {"n_rows": len(rows), "n_anomaly": sum(r["level"] == "anomaly" for r in rows), "n_watch": sum(r["level"] == "watch" for r in rows),
                "n_scale": sum(r["level"] == "scale" for r in rows),
                "max_score": max((r["score"] for r in rows), default=0.0)}

    return {"quality": q_rows, "time": t_rows,
            "summary": {"quality": summary(q_rows), "time": summary(t_rows)},
            "has": {"quality": bool((inn is not None and len(inn)) or (process is not None and len(process))), "time": bool(detail is not None and len(detail))},
            "train": train or None, "baseline_train": used, "train_matched": train in trains,
            "baseline": {"n_batches": baseline.get("n_batches"), "n_batches_train": b.get("n_batches"), "built_at": baseline.get("built_at"), "source": baseline.get("source")},
            "thresholds": {"anomaly": ANOMALY_SCORE, "watch": WATCH_SCORE, "min_anomaly_diff_min": MIN_ANOMALY_DIFF_MIN}}


def load_baseline(path) -> dict | None:
    p = pathlib.Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

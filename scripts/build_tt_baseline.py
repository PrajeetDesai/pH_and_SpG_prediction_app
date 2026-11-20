"""
Build the baseline for the anomaly tables (cdc_twin/ttanomaly.py) from a folder of real batch exports.

    python scripts/build_tt_baseline.py <folder with one sub-folder per batch> [models/tt_baseline.json]

Every batch folder must hold the raw tables (Batch Raw Details-Batch / -In / -Process / -Detail) and the plant system's own
"Batch Quality Anomalies Table" and "Batch Time Anomalies Table".  From the plant system's tables the script takes, per train
and per row key, the ideal value and the limits the plant system scores against; it then rebuilds both tables for every batch
with ttanomaly.analyze and writes how well they agree with the plant system's into the "validation" block of the baseline.
"""
import json, pathlib, re, sys, time
import numpy as np, pandas as pd
import _path  # noqa: F401
from cdc_twin import ttanomaly as tta

ROOT = pathlib.Path(sys.argv[1])
OUT = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else pathlib.Path(__file__).resolve().parents[1] / "models" / "tt_baseline.json"
MIN_EST_BATCHES = 30
rd = lambda f: pd.read_csv(f, dtype=str, keep_default_na=False) if f.exists() else None   # noqa: E731
num = lambda s: (float(m.group(0).replace(",", "")) if (m := re.search(r"[-+]?[\d,]*\.?\d+", str(s))) else np.nan)   # noqa: E731
up = lambda *a: "|".join(str(x).strip() for x in a).upper()   # noqa: E731

batches, Q, T = [], [], []
folders = sorted(p for p in ROOT.rglob("*") if p.is_dir() and (p / "Batch Raw Details-In-data.csv").exists())
print(f"{len(folders)} batch folders under {ROOT}", flush=True)
for i, d in enumerate(folders):
    bt = rd(d / "Batch Raw Details-Batch-data.csv")
    train = str(bt["Train_ID"].iloc[0]).strip() if bt is not None and len(bt) and "Train_ID" in bt else ""
    tabs = {"in": rd(d / "Batch Raw Details-In-data.csv"), "process": rd(d / "Batch Raw Details-Process-data.csv"),
            "detail": rd(d / "Batch Raw Details-Detail-data.csv"), "train": train}
    inst = tta.phase_instances(tabs["detail"], tabs["in"], tabs["process"])
    batches.append(dict(folder=d.name, train=train, tabs=tabs, raw_time=tta.raw_time_rows(inst)))
    for nm, lst in (("Batch Quality Anomalies Table-Data", Q), ("Batch Time Anomalies Table-Data", T)):
        x = rd(d / f"{nm}-data.csv")
        if x is not None and len(x):
            x["folder"] = d.name; x["train"] = train; lst.append(x)
    if (i + 1) % 50 == 0:
        print(f"  read {i + 1}", flush=True)
Q, T = pd.concat(Q, ignore_index=True), pd.concat(T, ignore_index=True)
for c in ("target", "ideal", "value", "score"):
    Q[c + "_n"] = Q[c].map(num)
cap = Q["capability"].str.split("|", expand=True); Q["lo"] = cap[0].map(num); Q["hi"] = cap[1].map(num)
Q["uom"] = Q["value"].str.extract(r"([A-Za-z%°/][A-Za-z%°/ ]*)$")[0].fillna("").str.strip()
Q["K"] = [up(a, b, c, d, e) for a, b, c, d, e in zip(Q["procedure"], Q["operation"], Q["phase"], Q["property"], Q["metric"])]
for c in ("ideal", "value", "diff", "score"):
    T[c + "_n"] = T[c].map(num)
T["K"] = [up(a, b, c, d) for a, b, c, d in zip(T["procedure"], T["operation"], T["phase"], T["metric"])]

med = lambda s: (None if s.dropna().empty else round(float(s.dropna().median()), 5))   # noqa: E731
base = {"source": f"MES exports of {len(folders)} real batches ({ROOT.name})", "built_at": time.strftime("%Y-%m-%d %H:%M"), "n_batches": len(folders), "trains": {}}
for train, bs in pd.DataFrame(batches).groupby("train"):
    q, t = Q[Q["train"] == train], T[T["train"] == train]
    units = q.groupby(q["procedure"].str.upper())["unit"].agg(lambda s: s.value_counts().index[0]).to_dict()
    for proc, g in t[t["metric"] != "Allocate Time"].groupby(t["procedure"].str.upper()):
        units.setdefault(proc, g["unit"].value_counts().index[0])
    for proc, g in t.groupby(t["procedure"].str.upper()):      # procedures that only ever appear with an allocate row
        units.setdefault(proc, g["unit"].value_counts().index[0])
    qb = {}
    for k, g in q.groupby("K"):
        lo_off, hi_off = med(g["target_n"] - g["lo"]), med(g["hi"] - g["target_n"])
        if med(g["lo"]) == 0:          # The plant system prints 0.0000 where a parameter has no lower capability limit (it then scores 0)
            lo_off = None
        qb[k] = {"ideal": med(g["ideal_n"]), "target": med(g["target_n"]), "lo_off": lo_off if lo_off and lo_off > 0 else None, "hi_off": hi_off if hi_off and hi_off > 0 else None,
                 "uom": g["uom"].value_counts().index[0] if len(g) else "", "n": int(g["folder"].nunique())}
    own = t[[units.get(p) == u for p, u in zip(t["procedure"].str.upper(), t["unit"])]]
    tb = {}
    for k, g in own.groupby("K"):
        s = g[(g["score_n"] >= 5) & (g["diff_n"] >= 0.3)]
        if len(s) < 3:
            s = g[(g["score_n"] >= 1) & (g["diff_n"] > 0)]
        lim = med(s["diff_n"] / s["score_n"] * 100.0) if len(s) else None
        if lim and lim > 0:
            tb[k] = {"ideal": med(g["ideal_n"]), "limit": round(lim, 3), "n": int(g["folder"].nunique()), "src": "plant"}
    # steps the plant system never listed in these batches (never slower than ideal): ideal and limit estimated from the batches themselves
    mine = pd.DataFrame([dict(K=up(r["KEY"], r["metric"]), v=r["value"]) for b in bs.itertuples() for r in b.raw_time])
    n_est = 0
    if len(mine):
        for k, g in mine.groupby("K"):
            if k in tb or len(g) < MIN_EST_BATCHES:
                continue
            m = float(g["v"].median()); rsd = 1.4826 * float((g["v"] - m).abs().median())
            tb[k] = {"ideal": round(m, 2), "limit": round(max(2.0, 3 * rsd, 0.5 * m), 2), "n": int(len(g)), "src": "estimated"}; n_est += 1
    base["trains"][train] = {"n_batches": int(len(bs)), "units": units, "quality": qb, "time": tb}
    print(f"train {train}: {len(bs)} batches | quality keys {len(qb)} | time keys {len(tb)} ({n_est} estimated) | units {len(units)}", flush=True)
base["default_train"] = max(base["trains"], key=lambda k: base["trains"][k]["n_batches"])

# ---------------------------------------------------------------------------------------------- validation against the plant system's own tables
qm, tm = [], []
for b in batches:
    res = tta.analyze(b["tabs"], base)
    if not res:
        continue
    for r in res["quality"]:
        qm.append(dict(folder=b["folder"], K=up(r["procedure"], r["operation"], r["phase"], r["property"], r["metric"]), my_value=r["value"], my_score=r["score"]))
    for r in res["time"]:
        tm.append(dict(folder=b["folder"], K=up(r["procedure"], r["operation"], r["phase"], r["metric"]), my_value=r["value"], my_score=r["score"], my_level=r["level"], est=r["estimated"]))
qm, tm = pd.DataFrame(qm), pd.DataFrame(tm)
qq = Q.dropna(subset=["value_n", "score_n"]).merge(qm, on=["folder", "K"], how="left")
hit = qq["my_value"].notna(); tol = (qq["value_n"].abs() * 1e-4).clip(lower=0.06)
v_ok = (qq["my_value"] - qq["value_n"]).abs() <= tol; s_ok = (qq["my_score"] - qq["score_n"]).abs() <= 2
tt_an, my_an = qq["score_n"] >= 100, qq["my_score"] >= 100
T["own"] = [base["trains"].get(tr, {}).get("units", {}).get(str(p).upper()) == u for tr, p, u in zip(T["train"], T["procedure"], T["unit"])]
tt = T[T["own"]].merge(tm, on=["folder", "K"], how="left")
thit = tt["my_value"].notna(); tv1 = (tt["my_value"] - tt["value_n"]).abs() <= 1.05
big = tt[tt["score_n"] >= 100]; big2 = big[big["diff_n"] >= tta.MIN_ANOMALY_DIFF_MIN]
mine_an = tm[(tm["my_level"] == "anomaly") & ~tm["est"]].merge(T[T["own"]][["folder", "K", "score_n"]], on=["folder", "K"], how="left")
pct = lambda x: None if not len(x) else round(float(np.mean(x)) * 100, 1)   # noqa: E731
val = {"quality": {"reference_rows": int(len(qq)), "rebuilt_pct": pct(hit), "value_equal_pct": pct(v_ok[hit]), "score_within_2_pct": pct(s_ok[hit]),
                   "reference_anomalies": int(tt_an.sum()), "anomalies_also_found_pct": pct(my_an[tt_an & hit]) if (tt_an & hit).any() else None,
                   "my_anomalies_confirmed_pct": pct(tt_an[my_an & hit]) if (my_an & hit).any() else None},
       "time": {"reference_rows": int(len(tt)), "rebuilt_pct": pct(thit), "value_within_1_min_pct": pct(tv1[thit]),
                "score_within_15_pct": pct(((tt["my_score"] - tt["score_n"]).abs() <= 15)[thit]),
                "reference_anomalies_2min": int(len(big2)), "anomalies_also_found_pct": pct(big2["my_level"] == "anomaly"),
                "my_anomalies": int(len(mine_an)), "my_anomalies_confirmed_pct": pct(mine_an["score_n"] >= 100), "my_anomalies_listed_by_reference_pct": pct(mine_an["score_n"].notna())},
       "note": "Raw exports carry whole minutes, the plant system works with seconds: time values can differ by about a minute."}
base["validation"] = val
OUT.write_text(json.dumps(base, indent=1), encoding="utf-8")
print(json.dumps(val, indent=1)); print("written", OUT, f"({OUT.stat().st_size / 1024:.0f} KB)")

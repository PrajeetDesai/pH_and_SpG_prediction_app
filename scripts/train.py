"""
Train the phase-wise pH / SG models and build the Golden Batch envelope.

    python scripts/train.py --data data/demo/demo_history_240_batches.zip --label synthetic-demo
    python scripts/train.py --data /path/to/real_batches.zip --label plant-history-2026

--data may be a ZIP, a directory of xlsx/csv files, a directory with one MES export folder per batch, or one multi-batch
file.  Outputs go to models/.  An export directory is read on all CPUs (--jobs) and duplicate folders of one batch are skipped.
"""
from __future__ import annotations
import argparse, json, pathlib, sys, time
import _path  # noqa: F401
import pandas as pd
from cdc_twin.model import load_batches, training_table, train, export_feature_table, _is_export_folder
from cdc_twin.golden import build_envelope, save
from cdc_twin.features import FEATURE_DOC, add_recent_history, LABEL_PLAUSIBLE, train_code

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "demo" / "demo_history_240_batches.zip"))
    ap.add_argument("--label", default="synthetic-demo (NOT plant data)")
    ap.add_argument("--out", default=str(ROOT / "models"))
    ap.add_argument("--splits", type=int, default=5)
    ap.add_argument("--exclude", default="", help="comma-separated batch ids to leave out of training (e.g. a held-out test set)")
    ap.add_argument("--feature-table", default=None, help="reuse a feature table csv written by an earlier run instead of re-reading --data")
    ap.add_argument("--jobs", type=int, default=None, help="processes used to read an export directory (default: all CPUs)")
    ap.add_argument("--features-only", action="store_true", help="write the feature table and stop (no training)")
    a = ap.parse_args()
    t0 = time.time()
    exclude = [x.strip() for x in a.exclude.split(",") if x.strip()]
    if a.feature_table:
        print(f"loading feature table {a.feature_table} ...")
        ft = pd.read_csv(a.feature_table, parse_dates=["start_time"], dtype={"batch_id": str})
        ft = add_recent_history(ft)          # always rebuilt, so the inputs follow the current history rules
        if "train_m1" not in ft.columns and "train" in ft.columns:
            ft["train_m1"] = ft["train"].map(train_code)
        results = plant_results(ft)          # known results of ALL batches, held-out ones included (the plant knows them)
        if exclude:
            ex = {str(int(x)) for x in exclude if x.isdigit()}
            ft = ft[~ft["batch_id"].astype(str).str.strip().map(lambda b: str(int(b)) if b.isdigit() else b).isin(ex)]
    elif pathlib.Path(a.data).is_dir() and any(_is_export_folder(p) for p in pathlib.Path(a.data).iterdir()):
        print(f"reading export folders in {a.data} ...")
        ft, files = export_feature_table(a.data, exclude_ids=exclude, n_jobs=a.jobs)
        by = pd.Series([f["status"] for f in files]).value_counts().to_dict()
        print(f"  folders: {by}")
        for f in files:
            if f["status"] in ("error", "duplicate"):
                print(f"   {f['status'].upper()} {f['name']}: {f.get('reason', '')}")
    else:
        print(f"loading {a.data} ...")
        batches, res, notes = load_batches(a.data, exclude_ids=exclude)
        errs = [i for i in res.issues if i.severity == "error"]
        print(f"  {len(batches)} batches, {len(res.records)} records, {len(errs)} ingest errors, {sum(1 for i in res.issues if i.severity=='warning')} warnings")
        for i in errs[:10]:
            print("   ERROR", i.message)
        ft = training_table(batches)
    if a.feature_table is None:
        results = plant_results(ft)
    labelled = ft[ft["phase"] == 14].dropna(subset=["ph", "sg"])
    print(f"  feature table: {len(ft)} rows (batch x phase); {len(labelled)} batches with final pH & SG labels")
    out = pathlib.Path(a.out); out.mkdir(exist_ok=True)
    ft.to_parquet(out / "training_feature_table.parquet") if _has_parquet() else ft.to_csv(out / "training_feature_table.csv", index=False)
    if a.features_only:
        print(f"feature table written to {out} in {time.time()-t0:.0f}s"); return
    env = build_envelope(ft)
    save(env, out / "golden_envelope.json")
    print(f"  golden envelope from {env['n_batches']} in-spec batches")
    results.to_csv(out / "plant_results.csv", index=False)
    print(f"  plant results for the recent-history inputs: {len(results)} batches -> plant_results.csv")
    metrics = train(ft, out, n_splits=a.splits, data_label=a.label)
    (out / "feature_doc.json").write_text(json.dumps(FEATURE_DOC, indent=1))
    print(f"done in {time.time()-t0:.0f}s -> {out}")


def plant_results(ft: pd.DataFrame) -> pd.DataFrame:
    """One row per labelled batch: the measured final pH / SG the live engine uses as recent plant history."""
    last = ft.sort_values("phase").groupby("batch_id").tail(1)
    cols = [c for c in ("batch_id", "start_time", "train", "ph", "sg") if c in last.columns]
    d = last[cols].rename(columns={"start_time": "batch_start"})
    d = d[d["ph"].between(*LABEL_PLAUSIBLE["ph"]) | d["sg"].between(*LABEL_PLAUSIBLE["sg"])]
    return d.sort_values("batch_start").reset_index(drop=True)


def _has_parquet():
    try:
        import pyarrow  # noqa
        return True
    except ImportError:
        return False


if __name__ == "__main__":
    main()

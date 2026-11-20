"""
Generate the SYNTHETIC demonstration dataset and the sample upload ZIPs.

  data/demo/history/                       240 synthetic batches in MES layout (xlsx + some csv) + manifest
  data/demo/demo_history_240_batches.zip   training ZIP (what scripts/train.py consumes by default)
  data/sample_upload/sample_real_batch_04267.zip        the ONE complete real batch from the attachments
  data/sample_upload/sample_synthetic_complete.zip      one complete synthetic batch (labels present)
  data/sample_upload/sample_in_progress_phase6.zip      a synthetic batch truncated during phase 6 (gel cooking)
  data/sample_upload/sample_in_progress_phase11.zip     a synthetic batch truncated after SLS dosing
  data/sample_upload/sample_multi_batch.zip             3 batches at different stages in one ZIP (one as csv)
  data/sample_upload/sample_bad_data.zip                deliberately broken files to exercise validation

Usage:  python scripts/generate_demo_data.py [--n 240]
"""
from __future__ import annotations
import argparse, io, pathlib, shutil, zipfile
import _path  # noqa: F401  (adds the project root to sys.path)
import pandas as pd
from cdc_twin.synth import generate_history, build_batch, write_batch_xlsx, truncate_at_phase, zip_dir
from cdc_twin.ingest import parse_file
from cdc_twin.phase_mapping import map_phases

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main(n):
    hist = ROOT / "data" / "demo" / "history"
    if hist.exists():
        shutil.rmtree(hist)
    man = generate_history(n, hist)
    zip_dir(hist, ROOT / "data" / "demo" / f"demo_history_{n}_batches.zip")
    print(f"history: {len(man)} batches -> {hist}  (flags present in {int((man['flags'] != '[]').sum())} batches)")
    print("pH range", man["ph"].min(), man["ph"].max(), " SG range", man["sg"].min(), man["sg"].max())

    up = ROOT / "data" / "sample_upload"; up.mkdir(exist_ok=True)
    # 1) real batch
    with zipfile.ZipFile(up / "sample_real_batch_04267.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(ROOT / "data" / "reference" / "batch_04267_steps.xlsx", "Batch_04267_Timings.xlsx")
    # 2) complete synthetic (seed outside the training range)
    t0 = pd.Timestamp("2026-09-20 05:10:00")
    df, meta = build_batch(90001, "09001", t0, "6240IN051B")
    (up / "sample_synthetic_complete.zip").write_bytes(_zip_bytes({"Batch_09001_Timings.xlsx": write_batch_xlsx(df, "09001", "6240IN051B")}))
    print("synthetic complete batch 09001: flags", meta["flags"], "ph", meta["ph"], "sg", meta["sg"])
    # 3) in-progress batches
    for seed, bid, k in ((90002, "09002", 6), (90003, "09003", 11)):
        df, meta = build_batch(seed, bid, t0 + pd.Timedelta(hours=6), "6240IN052A")
        phases = _phases_of(df, bid)
        tr = truncate_at_phase(df, k, phases)
        (up / f"sample_in_progress_phase{k}.zip").write_bytes(_zip_bytes({f"Batch_{bid}_Timings.xlsx": write_batch_xlsx(tr, bid, "6240IN052A")}))
        print(f"in-progress batch {bid} truncated at phase {k}: {len(tr)} records; flags {meta['flags']} (true ph {meta['ph']}, sg {meta['sg']})")
    # 4) multi batch
    files = {}
    for i, (seed, bid, k) in enumerate(((90004, "09004", 14), (90005, "09005", 9), (90006, "09006", 13))):
        df, meta = build_batch(seed, bid, t0 + pd.Timedelta(hours=12 + 7 * i), "6240IN05%dC" % (3 + i))
        if k < 14:
            df = truncate_at_phase(df, k, _phases_of(df, bid))
        if i == 1:
            d2 = df.copy(); d2.insert(0, "Batch ID", bid)
            files[f"batch_{bid}.csv"] = d2.to_csv(index=False).encode()
        else:
            files[f"Batch_{bid}_Timings.xlsx"] = write_batch_xlsx(df, bid, "6240IN05%dC" % (3 + i))
    files["notes.txt"] = b"a text file that the ingester must list as ignored\n"
    (up / "sample_multi_batch.zip").write_bytes(_zip_bytes(files))
    # 5) bad data
    df, meta = build_batch(90007, "09007", t0, "6240IN059A")
    bad = df.copy()
    bad.loc[bad.sample(6, random_state=1).index, "Start Time"] = "not a date"
    bad = pd.concat([bad, bad.iloc[10:14]])                         # duplicates
    bad.loc[bad["Procedure (Phase/Material)"] == "Na Silicate Output", "Actual"] = None   # missing silicate actual
    wrong_cols = df.rename(columns={"Start Time": "Began", "Procedure (Phase/Material)": "Thing"}).head(30)
    (up / "sample_bad_data.zip").write_bytes(_zip_bytes({
        "Batch_09007_Timings.xlsx": write_batch_xlsx(bad, "09007", "6240IN059A"),
        "unmappable_columns.csv": wrong_cols.to_csv(index=False).encode(),
        "screenshot.png": b"\x89PNG\r\n\x1a\n not really an image",
    }))
    print("sample uploads written to", up)


def _phases_of(df, bid):
    res = parse_file(write_batch_xlsx(df, bid, "X"), "x.xlsx")
    m, _ = map_phases(res.records)
    # parse_file preserves row order of the sheet -> align by position
    return pd.Series(m["phase"].values, index=df.index)


def _zip_bytes(files: dict) -> bytes:
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return bio.getvalue()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--n", type=int, default=240)
    main(ap.parse_args().n)

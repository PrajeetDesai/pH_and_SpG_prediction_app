"""
Add the time / quality anomaly tables to the batches that are already stored in the history.

    python scripts/refresh_tt.py [data/history.db]

Only the "tt" block of each stored result is (re)written, from the original file kept with the upload. Predictions,
findings, lab values and time stamps are left exactly as they are. Run it with the web server stopped.
"""
import pathlib, sys
import _path  # noqa: F401
from cdc_twin import ingest, ttanomaly
from cdc_twin.history import History

ROOT = pathlib.Path(__file__).resolve().parents[1]
db = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "history.db"
base = ttanomaly.load_baseline(ROOT / "models" / "tt_baseline.json")
if base is None:
    sys.exit("models/tt_baseline.json is missing - run scripts/build_tt_baseline.py first")
H = History(db)
done = skipped = 0
for u in H.list_uploads(5000):
    res = H.get_result(u["id"]); name, data = H.get_file(u["id"])
    if not res or not res.get("batches") or data is None or not str(name).lower().endswith(".zip"):
        skipped += 1
        continue
    raw = {}
    try:
        try:
            sources = ingest.discover_batch_sources(data, name)
        except Exception:   # noqa
            sources = [{"filename": name, "data": data}]
        for src in sources or [{"filename": name, "data": data}]:
            if str(src.get("filename", "")).lower().endswith(".zip") and isinstance(src.get("data"), (bytes, bytearray)):
                raw.update(ingest.read_zip(src["data"]).raw or {})
    except Exception as e:   # noqa
        print(f"  {name}: could not be read again ({e})")
    n = 0
    for bid, b in res["batches"].items():
        if not isinstance(b, dict) or not b.get("timeline"):
            continue
        try:
            tt = ttanomaly.analyze(raw.get(bid), base)
        except Exception as e:   # noqa
            tt = None; print(f"  {name} / {bid}: {e}")
        b["tt"] = tt; n += tt is not None
    if n:
        H.patch_result(u["id"], res); done += 1
        s = next(b["tt"]["summary"] for b in res["batches"].values() if isinstance(b, dict) and b.get("tt"))
        print(f"  {u['uploaded_at']}  {str(name)[:38]:38}  quality {s['quality']['n_anomaly']:>2} anomalies / {s['quality']['n_rows']:>3} rows   time {s['time']['n_anomaly']:>2} anomalies / {s['time']['n_rows']:>3} rows")
    else:
        skipped += 1
print(f"{done} stored uploads updated, {skipped} left as they were (no raw export tables or no stored file)")

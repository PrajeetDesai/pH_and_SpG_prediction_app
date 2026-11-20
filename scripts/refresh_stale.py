"""
Check again the stored batches that stand at step 14 but are still shown as "In progress".

    python scripts/refresh_stale.py [data/history.db]

Those results were made by an older version of the reader, which missed the record that closes the batch. Each such
upload is analysed again from the original file kept with it; lab values that a user typed in are kept. All other
uploads are left exactly as they are. Run it with the web server stopped.
"""
import pathlib, sys
import _path  # noqa: F401
from cdc_twin.history import History
from cdc_twin.predict import Engine

ROOT = pathlib.Path(__file__).resolve().parents[1]
db = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "history.db"
H, E = History(db), Engine(ROOT / "models")
done = 0
for u in H.list_uploads(5000):
    res = H.get_result(u["id"])
    bs = (res or {}).get("batches") or {}
    stale = [bid for bid, b in bs.items() if isinstance(b, dict) and (b.get("status") or {}).get("current_phase") == 14 and not b["status"].get("complete")]
    if not stale:
        continue
    name, data = H.get_file(u["id"])
    if data is None:
        print(f"  {name}: the original file is not stored, left as it is"); continue
    typed = {bid: {k: b["actual"].get(k) for k in ("ph", "sg")} for bid, b in bs.items()
             if isinstance(b, dict) and (b.get("actual") or {}).get("source") == "entered by user"}
    new = E.analyze_upload(data, name, actuals=typed or None)
    if not new.get("ok"):
        print(f"  {name}: could not be analysed again ({new.get('error')}), left as it is"); continue
    changed = []
    for bid in stale:
        nb = new["batches"].get(bid)
        if nb and nb["status"].get("complete"):
            bs[bid] = nb; changed.append(bid)
    if changed:
        H.patch_result(u["id"], res); done += 1
        print(f"  {name}: batch {', '.join(changed)} is now counted as finished")
    else:
        print(f"  {name}: still not finished after a new check, left as it is")
print(f"{done} stored uploads updated")

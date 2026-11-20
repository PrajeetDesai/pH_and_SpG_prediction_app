"""
The demo database for the live mode - try the live connection without the plant server.

    python scripts/live_demo_db.py build [--n 6] [--db data/history.db] [--out data/live_demo.db] [--from FOLDER ...]
    python scripts/live_demo_db.py play  [--minutes 4] [--out data/live_demo.db]

build  copies real batches into a SQLite file with the tables of the MES batch history (BatchIdLog, MaterialInput,
       MaterialOutput, ProcessVar, BatchDetail): from the stored uploads in the history database, or from batch folders
       of export files (--from).
play   plays the newest of them as if it were running now: its records are added a few at a time, under batch number
       D<number>, over --minutes minutes.  With the dashboard in live mode on the demo database (Upload batch >
       Live database > Demo database), the prediction of that batch updates by itself while the records arrive.

The same can be done from the dashboard: Upload batch > Live database > Demo database > Start the live demo.
"""
from __future__ import annotations
import argparse, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin import livedb                 # noqa: E402
from cdc_twin.history import History        # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["build", "play"])
    ap.add_argument("--n", type=int, default=6, help="how many batches to copy (build)")
    ap.add_argument("--db", default=str(ROOT / "data" / "history.db"), help="history database to copy the batches from (build)")
    ap.add_argument("--from", dest="folders", nargs="*", default=None, help="batch folders of export files instead of the history (build)")
    ap.add_argument("--out", default=str(ROOT / livedb.DEFAULTS["path"]), help="the demo database file")
    ap.add_argument("--minutes", type=float, default=4.0, help="how long the played batch takes (play)")
    a = ap.parse_args()
    if a.action == "build":
        hist = None if a.folders else History(a.db)
        r = livedb.build_demo(hist, a.out, a.n, a.folders)
        print(f"demo database {a.out}: {len(r['batches'])} batches ({', '.join(r['batches'])})")
        return
    p = livedb.DemoPlayer(a.out, None, a.minutes).start()
    while p.alive():
        i = p.info()
        print(f"\r  batch {i['batch_id'] or '...'}: {i['rows']}/{i['total']} records ({i['pct']} %)   ", end="", flush=True)
        time.sleep(2)
    i = p.info()
    print(f"\r  batch {i['batch_id']}: {i['rows']}/{i['total']} records - {'done' if i['finished'] else i['error'] or 'stopped'}          ")


if __name__ == "__main__":
    main()

"""
List (and with --delete remove) the uploads that have no batch: failed analyses. They are not shown on the History
page, so they cannot be deleted there, but their stored file still fills the database. Removing them gives that
space back to the disk.

    python scripts/compact_history.py                 list them, change nothing
    python scripts/compact_history.py --delete        remove them and shrink data/history.db
    python scripts/compact_history.py other.db --delete
"""
import argparse, pathlib, sys
import _path  # noqa: F401
from cdc_twin.history import History

ROOT = pathlib.Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("db", nargs="?", default=str(ROOT / "data" / "history.db"))
ap.add_argument("--delete", action="store_true", help="remove the listed uploads (otherwise only list them)")
a = ap.parse_args()

db = pathlib.Path(a.db)
if not db.exists():
    sys.exit(f"no database at {db}")
h = History(db)
orphans = h.orphan_uploads()
before = db.stat().st_size / 1048576
print(f"{db}: {before:.1f} MB, {len(orphans)} upload(s) without any batch")
for o in orphans:
    print(f"  {o['uploaded_at']}  {o['id']}  {o['mb']:7.1f} MB  {o['filename']}")
if not orphans or not a.delete:
    if orphans:
        print("nothing changed; add --delete to remove them")
    sys.exit(0)
for o in orphans:
    with h._conn() as c:
        c.execute("DELETE FROM uploads WHERE id=?", (o["id"],))
if h.compact():
    print(f"removed {len(orphans)}; database now {db.stat().st_size / 1048576:.1f} MB")
else:
    print(f"removed {len(orphans)}; the file could not be shrunk now (in use) - run this again with the server stopped")

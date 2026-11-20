"""
Analyse every stored upload again with the models now in models/ (run after retraining).

    python scripts/reanalyse_history.py [data/history.db] [--models models]

Why: the plant calibration learns from (lab value - raw model prediction) of the stored batches. After a retraining those
stored predictions come from the old model, so they would shift the new model's predictions by the wrong amount.
This script re-runs each upload from the original file kept with it, in two passes:
  1. raw predictions of the new model for every stored batch (no calibration),
  2. the final result with the plant calibration built from pass 1 (each batch excluded from its own calibration).
Kept as they are: upload time, file, lab values typed in by a user, the calibration on/off flag, notes.
Uploads whose original file is not stored are left untouched. A copy of the database is written first
(<name>.before_reanalyse.db). Run it with the web server stopped.
"""
import pathlib, shutil, sys
import _path  # noqa: F401
from cdc_twin.history import History
from cdc_twin.predict import Engine

ROOT = pathlib.Path(__file__).resolve().parents[1]
args = [a for a in sys.argv[1:] if not a.startswith("--")]
models_dir = pathlib.Path(sys.argv[sys.argv.index("--models") + 1]) if "--models" in sys.argv else ROOT / "models"
if "--models" in sys.argv:
    args.remove(str(sys.argv[sys.argv.index("--models") + 1]))
db = pathlib.Path(args[0]) if args else ROOT / "data" / "history.db"
backup = db.with_name(db.stem + ".before_reanalyse.db")
shutil.copy2(db, backup)
print(f"backup written: {backup}")
H, E = History(db), Engine(models_dir)
print(f"models: {E.models.summary.get('data_label') if E.models else 'none'}")


def typed_actuals(res):
    return {bid: {k: (b.get("actual") or {}).get(k) for k in ("ph", "sg")} for bid, b in (res.get("batches") or {}).items()
            if isinstance(b, dict) and (b.get("actual") or {}).get("source") == "entered by user"}


def run(pass_no):
    done = skipped = failed = 0
    for u in sorted(H.list_uploads(100000), key=lambda u: u["uploaded_at"]):
        old = H.get_result(u["id"]); name, data = H.get_file(u["id"])
        if not old or data is None:
            skipped += 1; continue
        new = E.analyze_upload(data, name, actuals=typed_actuals(old) or None)
        if not new.get("ok"):
            failed += 1; print(f"  {name}: could not be analysed again ({new.get('error')}), left as it is"); continue
        for bid, nb in list(new.get("batches", {}).items()):
            ob = (old.get("batches") or {}).get(bid)
            if isinstance(ob, dict) and isinstance(nb, dict):
                for k, v in ob.items():          # keep blocks the server adds after the analysis (e.g. ids)
                    nb.setdefault(k, v)
        for k in ("upload_id", "uploaded_at"):
            if k in old:
                new[k] = old[k]
        H.patch_result(u["id"], new)
        H.update_summary(u["id"], new)
        done += 1
    print(f"pass {pass_no}: {done} uploads analysed again, {skipped} without a stored file left as they are, {failed} failed")


E.calibration_rows = []          # pass 1: raw new-model predictions only
run(1)
E.calibration_rows = H.calibration_rows()
run(2)
print("done")

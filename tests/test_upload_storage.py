"""A zipped export folder is split into its batch folders, failed uploads do not keep their file, deleting gives the
space back, and the batches the model was trained on never calibrate it."""
import io, os, pathlib, sys, zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin.ingest import discover_batch_sources   # noqa: E402
from cdc_twin.history import History                 # noqa: E402
from cdc_twin import calibration as calib            # noqa: E402


def _export_zip(prefix, folders):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in folders:
            z.writestr(f"{prefix}{f}/Batch Raw Details-Batch-{f}.csv", f"batch_log_id,batch_id,recipe_id\n1,{f[-5:]},R1\n")
            z.writestr(f"{prefix}{f}/Batch Raw Details-In-{f}.csv", "material_name,actual_qty,mtrl_lot_id\nWater,10,L1\n")
    return buf.getvalue()


def test_zipped_export_folder_is_split_into_batches():
    folders = ["26061609-03300", "26061611-03301", "26061612-03302"]
    for prefix in ("", "CDC_AUG_FROM_3300_TO_4783/", "outer/CDC_AUG/"):          # loose folders, one or two wrapper folders
        s = discover_batch_sources(_export_zip(prefix, folders), "export.zip")
        assert [x["filename"] for x in s] == [f"{f}.zip" for f in folders], prefix
    one = discover_batch_sources(_export_zip("CDC/", folders[:1]), "one.zip")    # one batch folder: still a single batch
    assert len(one) == 1 and one[0]["filename"] == "one.zip"


def test_failed_upload_keeps_no_file_and_delete_compacts(tmp_path):
    h = History(tmp_path / "h.db")
    big = os.urandom(3_000_000)                                                   # does not compress: a real-size stored file
    failed = h.record({"ok": False, "batches": {}}, "big.zip", big)
    ok = h.record({"ok": True, "batches": {"1": {"ok": False}}}, "one.zip", b"abc")
    assert h.get_file(failed) == (None, None) and h.get_file(ok)[1] == b"abc"
    assert [o["id"] for o in h.orphan_uploads()] == [failed]
    h.record({"ok": True, "batches": {"2": {"ok": False}}}, "big2.zip", big + b"y")
    size = (tmp_path / "h.db").stat().st_size
    h.delete([u["id"] for u in h.list_uploads() if u["filename"] == "big2.zip"][0])
    assert (tmp_path / "h.db").stat().st_size < size


def test_trained_batches_do_not_calibrate():
    saved = calib.TRAINED
    try:
        calib.set_trained(["04267"])
        rows = [{"batch_id": "4267", "actual_ph": 9.7, "raw_pred_ph": 9.7, "actual_sg": None, "raw_pred_sg": None},
                {"batch_id": "5000", "actual_ph": 9.6, "raw_pred_ph": 9.7, "actual_sg": None, "raw_pred_sg": None}]
        c = calib.compute(rows)
        assert c["ph"]["batches"] == ["5000"] and c["trained_left_out"] == 1
    finally:
        calib.TRAINED = saved

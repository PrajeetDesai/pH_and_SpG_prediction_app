import pathlib, zipfile, io, tempfile, os, sys
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin.ingest import discover_batch_sources
from cdc_twin.history import History
from cdc_twin.predict import Engine

def test_discover_batch_sources_nested_zips():
    test_dir = pathlib.Path(r"C:\Users\Prajeet.desai\Downloads\testing_batches")
    if not test_dir.exists():
        pytest.skip("Testing batches directory not found")

    batch_zips = sorted(list(test_dir.glob("*.zip")))[:3]
    if len(batch_zips) < 3:
        pytest.skip("Not enough test batches found")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for b in batch_zips:
            zf.writestr(b.name, b.read_bytes())
    bulk_bytes = buf.getvalue()

    sources = discover_batch_sources(bulk_bytes, "multi_pack.zip")
    assert len(sources) == 3
    assert {s["filename"] for s in sources} == {b.name for b in batch_zips}

def test_bulk_processing_individual_history(tmp_path):
    test_dir = pathlib.Path(r"C:\Users\Prajeet.desai\Downloads\testing_batches")
    if not test_dir.exists():
        pytest.skip("Testing batches directory not found")

    batch_zips = sorted(list(test_dir.glob("*.zip")))[:2]
    if len(batch_zips) < 2:
        pytest.skip("Not enough test batches found")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for b in batch_zips:
            zf.writestr(b.name, b.read_bytes())
    bulk_bytes = buf.getvalue()

    sources = discover_batch_sources(bulk_bytes, "bulk_two_batches.zip")
    assert len(sources) == 2

    db_path = tmp_path / "history_test.db"
    hist = History(db_path)
    engine = Engine(ROOT / "models")

    events = []
    for idx, src in enumerate(sources, 1):
        s_name = src["filename"]
        s_data = src["data"]
        single_res = engine._analyze_single_upload(s_data, s_name, None)
        assert single_res["ok"] is True
        assert len(single_res["batch_ids"]) >= 1

        sub_uid = hist.record(single_res, s_name, s_data, source="upload", data_label="bulk test")
        assert sub_uid is not None
        single_res["upload_id"] = sub_uid

        # Verify individual history entry exists
        stored = hist.get_result(sub_uid)
        assert stored is not None
        assert stored["upload_id"] == sub_uid
        assert len(stored["batches"]) >= 1

    # Check that hist.list_uploads contains both separate batch entries
    uploads = hist.list_uploads(10)
    assert len(uploads) == 2
    upload_filenames = {u["filename"] for u in uploads}
    assert upload_filenames == {b.name for b in batch_zips}

    # Check batches table
    batches = hist.list_batches(10)
    assert len(batches) == 2


def test_server_bulk_analyze_api(tmp_path):
    test_dir = pathlib.Path(r"C:\Users\Prajeet.desai\Downloads\testing_batches")
    if not test_dir.exists():
        pytest.skip("Testing batches directory not found")

    batch_zips = sorted(list(test_dir.glob("*.zip")))[:2]
    if len(batch_zips) < 2:
        pytest.skip("Not enough test batches found")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for b in batch_zips:
            zf.writestr(b.name, b.read_bytes())
    bulk_bytes = buf.getvalue()

    sys.path.insert(0, str(ROOT / "app"))
    import server
    app = server.create_app(ROOT / "models", tmp_path / "h_api.db", seed=False)
    client = app.test_client()

    # Upload bulk ZIP
    res = client.post("/api/analyze", data={"file": (io.BytesIO(bulk_bytes), "bulk_test_pack.zip")}, content_type="multipart/form-data").get_json()
    assert "job" in res
    jid = res["job"]

    for _ in range(600):
        j = client.get(f"/api/job/{jid}?since=0&result=1").get_json()
        if j["state"] in ("done", "error"):
            break
        import time; time.sleep(0.1)

    assert j["state"] == "done", j.get("error")
    job_res = j["result"]
    assert job_res["ok"] is True
    assert job_res["total_batches"] == 2
    assert len(job_res["batch_ids"]) == 2

    # Verify history has individual entries for each batch
    hist_res = client.get("/api/history").get_json()
    uploads = hist_res["uploads"]
    assert len(uploads) == 2
    filenames = {u["filename"] for u in uploads}
    assert filenames == {b.name for b in batch_zips}

    # Verify individual history item retrieval
    for u in uploads:
        uid = u["id"]
        item = client.get(f"/api/history/{uid}").get_json()
        assert item["ok"] is True
        assert len(item["batches"]) == 1


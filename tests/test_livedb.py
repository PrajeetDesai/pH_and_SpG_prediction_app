"""Live database link (cdc_twin/livedb.py): names are checked, database spellings become the export columns, the tables
of one batch go through the normal upload pipeline, and the watcher analyses a batch again only when its tables changed."""
import pathlib, sqlite3, sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from cdc_twin import livedb                       # noqa: E402
from cdc_twin.ingest import bundle_files, read_zip, export_role   # noqa: E402


def test_quote_refuses_anything_but_names():
    assert livedb.quote("dbo.BatchIdLog", "mssql") == "[dbo].[BatchIdLog]"
    assert livedb.quote("BatchIdLog", "sqlite") == '"BatchIdLog"'
    for bad in ("x; DROP TABLE y", "a'b", "t--", "(select 1)", ""):
        with pytest.raises(livedb.LiveError):
            livedb.quote(bad, "mssql")


def test_config_keeps_no_password_and_clamps_numbers():
    c = livedb.clean_config({"kind": "odbc", "odbc": "DRIVER={X};SERVER=s;PWD={se;cret};UID=u", "poll_seconds": 1, "watch": 99})
    assert "secret" not in c["odbc"] and "PWD" not in c["odbc"].upper() and "UID=u" in c["odbc"]
    assert livedb.odbc_password("DRIVER={X};PWD={se;cret}") == "se;cret"
    assert c["poll_seconds"] == 15 and c["watch"] == 20
    with pytest.raises(livedb.LiveError):
        livedb.clean_config({"tables": {"batch": "BatchIdLog; DELETE FROM x"}})


def _demo_db(path: pathlib.Path):
    """A tiny batch-history database that spells some columns the way other databases do."""
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE BatchIdLog (Batch_Log_ID TEXT, Batch_ID TEXT, Train_ID TEXT, Lot_ID TEXT, Log_Open_DT TEXT)')
    con.execute("INSERT INTO BatchIdLog VALUES ('L1', '07001', 'INOCM3', 'LOT1', '2026-11-18 08:00:00')")
    con.execute('CREATE TABLE MaterialInput (Batch_Log_ID TEXT, Datetime TEXT, Unit_or_Connection TEXT, UnitProcedure_ID TEXT, Operation_ID TEXT, '
                'Phase_ID TEXT, Phase_Instance_ID TEXT, Material_ID TEXT, Material_Name TEXT, UnitOfMeasure TEXT, Actual_Qty REAL, Target_Qty REAL)')
    con.executemany("INSERT INTO MaterialInput VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
        ("L1", "2026-11-18 08:05:00", "M3331904", "SORBITOL", "ADD Sorbitol", "ADD", "P1", "M06523", "SORBITOL", "Kg", 1100.0, 1099.85),
        ("L1", "2026-11-18 08:20:00", "M3331905", "CP HOT WATER", "MAN ADD WATER", "MAN", "P2", "M00001", "WATER", "Kg", 950.0, 951.0)])
    con.execute('CREATE TABLE ProcessVar (Batch_Log_ID TEXT, Datetime TEXT, UnitProcedure_ID TEXT, Operation_ID TEXT, Phase_ID TEXT, '
                'Phase_Instance_ID TEXT, Parameter_ID TEXT, Actual_Value TEXT, Target_Value TEXT, UnitOfMeasure TEXT)')
    con.execute("INSERT INTO ProcessVar VALUES ('L1', '2026-11-18 08:06:00', 'SORBITOL', 'ADD Sorbitol', 'ADD', 'P1', 'QTY', '1100.0', '1099.85', 'Kg')")
    con.execute('CREATE TABLE BatchDetail (Batch_Log_ID TEXT, Datetime TEXT, UnitProcedure_ID TEXT, Operation_ID TEXT, Phase_ID TEXT, '
                'Phase_Instance_ID TEXT, Action_CD TEXT)')
    con.executemany("INSERT INTO BatchDetail VALUES (?,?,?,?,?,?,?)", [
        ("L1", "2026-11-18 08:04:00", "SORBITOL", "ADD Sorbitol", "ADD", "P1", "200"),
        ("L1", "2026-11-18 08:07:00", "SORBITOL", "ADD Sorbitol", "ADD", "P1", "215")])
    con.commit(); con.close()


def test_tables_become_export_files(tmp_path):
    db = tmp_path / "hist.db"; _demo_db(db)
    cfg = livedb.clean_config({"kind": "sqlite", "path": str(db), "tables": {"out": ""}})
    with livedb.Source(cfg) as s:
        chk = s.check()
        assert all(chk[r]["ok"] for r in livedb.REQUIRED_ROLES), chk
        assert chk["detail"]["ok"], chk["detail"]          # 'Code' is found as Action_CD
        recent = s.recent(3)
        assert [r["batch_id"] for r in recent] == ["07001"] and recent[0]["train"] == "INOCM3"
        frames, lid = s.frames(batch_id="7001")            # the leading zero may be left out
        assert lid == "L1" and len(frames["in"]) == 2
    files = dict(livedb.export_files(frames))
    assert {export_role(n, raw) for n, raw in files.items()} == {"batch", "in", "process", "detail"}
    detail_head = files["Batch Raw Details-Detail-data.csv"].decode().splitlines()[0]
    assert "Code" in detail_head and "DateTime" in detail_head           # renamed / filled from Action_CD and Datetime
    data, name = bundle_files(list(files.items()), "07001")
    assert name == "7001.zip"            # the same batch number an uploaded export file gets (leading zeros dropped)
    res = read_zip(data)
    assert set(res.records["batch_id"]) == {"7001"} and len(res.records) >= 3
    assert res.records["start_time"].notna().all()


def test_watcher_analyses_again_only_when_tables_change(tmp_path):
    db = tmp_path / "hist.db"; _demo_db(db)
    calls = []

    def analyze(data, name, uid, label):
        calls.append(uid)
        return {"ok": True, "upload_id": uid, "uploaded_at": f"t{len(calls)}",
                "batches": {"7001": {"ok": True, "current_phase": 1, "status": {"complete": False}, "prediction": {}}}}

    run = livedb.LiveRunner(tmp_path / "live.json", analyze)
    run.set_config({"kind": "sqlite", "path": str(db), "tables": {"out": ""}, "watch": 2})
    st = run.poll_once()
    assert st["last_error"] is None and len(calls) == 1 and st["watching"][0]["step"] == 1
    assert st["watching"][0]["batch_id"] == "7001"           # shown as in the result, not as spelled in the database
    run.poll_once()
    assert len(calls) == 1                                   # nothing changed: no new analysis
    con = sqlite3.connect(db)
    con.execute("INSERT INTO BatchDetail VALUES ('L1', '2026-11-18 08:30:00', 'CP HOT WATER', 'MAN ADD WATER', 'MAN', 'P2', '200')")
    con.commit(); con.close()
    st = run.poll_once()
    assert len(calls) == 2 and calls[0] == calls[1]          # changed: analysed again, same history entry
    assert st["watching"][0]["version"] == 2
    saved = (tmp_path / "live.json").read_text()
    assert "password" not in saved.lower()


def test_watcher_reports_a_wrong_database_in_plain_words(tmp_path):
    run = livedb.LiveRunner(tmp_path / "live.json", lambda *a: {})
    run.set_config({"kind": "sqlite", "path": str(tmp_path / "missing.db")})
    st = run.poll_once()
    assert "does not exist" in (st["last_error"] or "")
    t = run.test()
    assert t["ok"] is False and t["connected"] is False

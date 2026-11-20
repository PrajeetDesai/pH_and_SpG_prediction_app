"""Loose MES export files (CSV / Excel) uploaded together instead of a ZIP."""
import io, pathlib, sys, time, zipfile
import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin.ingest import (bundle_files, read_zip, read_table, export_role, export_role_from_columns,   # noqa: E402
                             discover_batch_sources)

SAMPLE_DIR = pathlib.Path(r"C:\Users\Prajeet.desai\Downloads\CDC_NEW_TEST_DATA\3761-3820\3761-3820\26070918-03764")

IN_CSV = ('"Batch_Log_ID","DateTime","UnitOrConnection","UnitProcedure_ID","Operation_ID","Phase_ID","Phase_Instance_ID","Material_Parameter","Phase_Label","Material_ID","Material_Instance_ID","Material_Name","UnitOfMeasure","Mtrl_Campaign_ID","Mtrl_Lot_ID","Mtrl_Batch_ID","Actual_Qty","Target_Qty","Batch_Server_Name","DateTimeUTC","HighDeviationValue","LowDeviationValue","UID"\n'
          '"X","Jul 10th, 2026 at 05:46","M3347","TIO2","TIO2","MAN","1","QTY","78","M06198","1","Titanium Dioxide","Kg"," ","L"," ","13.0452","13.0000"," ","Jul 10th, 2026 at 00:16","0.1","0.1","1"\n'
          '"X","Jul 10th, 2026 at 07:30","M3334","SILICATE","SILICATE","MAN","2","QTY","79","M01","2","Sodium Silicate","Kg"," ","L"," ","52.1","52.0"," ","Jul 10th, 2026 at 02:00","0.1","0.1","2"\n')
PROC_CSV = ('Batch_Log_ID,DateTime,UnitOrConnection,UnitProcedure_ID,Operation_ID,Phase_ID,Phase_Instance_ID,Phase_Label,Parameter_ID,Actual_Value,Target_Value,UnitOfMeasure,Batch_Server_Name,DateTimeUTC,HighDeviationValue,LowDeviationValue,HighLimitValue,LowLimitValue\n'
            'X,"Jul 10th, 2026 at 05:45",M3343,ABS SILICA,ABS SILICA,QTY,1,67,QTY,52.0,52.0,Kg, ,"Jul 10th, 2026 at 00:15",0,0,0,0\n'
            'X,"Jul 10th, 2026 at 09:45",M3350,MIXER,MIXER,PHC,2,68,PH,9.7,9.65,pH, ,"Jul 10th, 2026 at 04:15",0,0,0,0\n')
OUT_CSV = ('"Batch_Log_ID","DateTime","UnitOrConnection","UnitProcedure_ID","Operation_ID","Phase_ID","Phase_Instance_ID","Material_Parameter","Phase_Label","Material_ID","Material_Name","UnitOfMeasure","Actual_Qty","Target_Qty","Batch_Server_Name","DateTimeUTC"\n'
           '"X","Jul 10th, 2026 at 07:32","M3333331","GEL TANK","GEL PREPARATION","XFR","1","QTY","200","I-Sorbitol","Sorbitol Output","Kg","1120.5","1125.85"," ","Jul 10th, 2026 at 02:02"\n')
BATCH_CSV = ('"Batch_Log_ID","Campaign_ID","Lot_ID","Batch_ID","Product_ID","Product_Name","Recipe_ID","Recipe_Name","Recipe_Version","Recipe_State","Recipe_Type","Recipe_Approval_CD","Train_ID","Batch_Size","Archive_CD","Log_Open_DT","Batch_Server_Name","Formula_Name","Log_Open_DT_UTC","Batch_Auto_Start"\n'
             '"X","C","LOT9","09999","P","CDC","R","CDC","4","Production","Main Mixer","305","INOCM3","5200","N","2026-07-10T00:05:12Z"," ","<default>","2026-07-09T18:35:12Z",""\n')
TIME_CSV = ('"unit","procedure","startTime","endTime","metric","ideal","value","diff","score","detailLink"\n'
            '"Liquid SLS Weigh Tank T-348","SLS","10-Jul-26 00:15:05","10-Jul-26 00:19:52","Run Time","5.4 min","4.5 min","-0.9 min","-15","Analyze"\n')


def _xlsx(csv_text: str) -> bytes:
    df = pd.read_csv(io.StringIO(csv_text))
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, index=False, sheet_name="data")
    return buf.getvalue()


def test_role_from_headers_only():
    assert export_role_from_columns(pd.read_csv(io.StringIO(IN_CSV)).columns) == "in"
    assert export_role_from_columns(pd.read_csv(io.StringIO(OUT_CSV)).columns) == "out"
    assert export_role_from_columns(pd.read_csv(io.StringIO(PROC_CSV)).columns) == "process"
    assert export_role_from_columns(pd.read_csv(io.StringIO(BATCH_CSV)).columns) == "batch"
    assert export_role_from_columns(pd.read_csv(io.StringIO(TIME_CSV)).columns) == "time"
    assert export_role_from_columns(["Step", "Unit Code", "Procedure", "Start Time", "Actual"]) is None


def test_renamed_files_recognised_by_content():
    # user renamed every file: the role must still come from the headers, for csv and for xlsx
    assert export_role("materials.csv", IN_CSV.encode()) == "in"
    assert export_role("params.xlsx", _xlsx(PROC_CSV)) == "process"
    assert export_role("header.xlsx", _xlsx(BATCH_CSV)) == "batch"
    assert read_table(_xlsx(IN_CSV), "materials.xlsx").shape[0] == 2


def test_bundle_loose_files_then_read_zip_same_pipeline():
    files = [("renamed_in.csv", IN_CSV.encode()), ("renamed_process.xlsx", _xlsx(PROC_CSV)),
             ("renamed_out.csv", OUT_CSV.encode()), ("hdr.xlsx", _xlsx(BATCH_CSV)), ("times.csv", TIME_CSV.encode())]
    data, name = bundle_files(files)
    assert name == "9999.zip"                        # batch id taken from the header table (same id the ZIP path yields)
    assert zipfile.ZipFile(io.BytesIO(data)).namelist() == [n for n, _ in files]
    srcs = discover_batch_sources(data, name)
    assert len(srcs) == 1 and srcs[0]["type"] == "zip"   # one batch, not split into 5 "batches"
    res = read_zip(data)
    assert res.batch_ids == ["9999"] or res.batch_ids == ["09999"]
    parsed = {f["name"]: f["status"] for f in res.files}
    assert all(parsed[n] == "parsed" for n, _ in files), parsed
    assert set(res.records["category"]) >= {"Charge", "Process", "Transfer", "Timing"}
    assert not [i for i in res.issues if i.code == "MISSING_TABLE"]


def test_bundle_three_files_warns_about_missing_tables():
    files = [("Batch Raw Details-In-data.csv", IN_CSV.encode()), ("Batch Raw Details-Process-data.csv", PROC_CSV.encode()),
             ("Batch Raw Details-Out-data.csv", OUT_CSV.encode())]
    data, name = bundle_files(files)
    assert name.startswith("Batch_Raw_Details")      # common prefix of the file names, no header table
    res = read_zip(data)
    assert len(res.records) == 5
    miss = [i for i in res.issues if i.code == "MISSING_TABLE"]
    assert miss and miss[0].severity == "info" and "Phase timings" in miss[0].message and "Batch header" in miss[0].message
    # a user-typed batch id names the batch when there is no header table; the header table always wins
    data2, name2 = bundle_files(files, "03777")
    assert name2 == "03777.zip" and read_zip(data2).batch_ids == ["03777"]
    data3, name3 = bundle_files(files + [("Batch Raw Details-Batch-data.csv", BATCH_CSV.encode())], "03777")
    assert name3 == "9999.zip" and read_zip(data3).batch_ids == ["9999"]


def test_real_sample_folder_loose_files():
    if not SAMPLE_DIR.exists():
        pytest.skip("sample export folder not available on this machine")
    files = [(p.name, p.read_bytes()) for p in sorted(SAMPLE_DIR.glob("*.csv"))]
    data, name = bundle_files(files)
    assert name == "3764.zip"
    res = read_zip(data)
    assert res.batch_ids == ["3764"]
    assert len(res.records) == 223
    three = [(n, b) for n, b in files if any(k in n for k in ("Details-In", "Details-Process", "Details-Out"))]
    res3 = read_zip(bundle_files(three)[0])
    assert res3.batch_ids and len(res3.records) == 36 + 135 + 15


def test_server_accepts_loose_files(tmp_path):
    sys.path.insert(0, str(ROOT / "app"))
    import server
    app = server.create_app(ROOT / "models", tmp_path / "h.db", seed=False)
    client = app.test_client()
    ident = client.post("/api/identify", data={"files": [(io.BytesIO(IN_CSV.encode()), "a.csv"), (io.BytesIO(_xlsx(PROC_CSV)), "b.xlsx")]},
                        content_type="multipart/form-data").get_json()
    assert [f["role"] for f in ident["files"]] == ["in", "process"]
    data = {"files": [(io.BytesIO(IN_CSV.encode()), "Batch Raw Details-In-data.csv"),
                      (io.BytesIO(_xlsx(PROC_CSV)), "Batch Raw Details-Process-data.xlsx"),
                      (io.BytesIO(OUT_CSV.encode()), "Batch Raw Details-Out-data.csv"),
                      (io.BytesIO(BATCH_CSV.encode()), "Batch Raw Details-Batch-data.csv")]}
    r = client.post("/api/analyze", data=data, content_type="multipart/form-data").get_json()
    assert "job" in r and r["bundled"] == "9999.zip" and r["roles"]["Batch Raw Details-Process-data.xlsx"] == "process"
    for _ in range(600):
        j = client.get(f"/api/job/{r['job']}?since=0&result=1").get_json()
        if j["state"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert j["state"] == "done", j.get("error")
    assert j["result"]["ok"] is True and len(j["result"]["batch_ids"]) == 1
    hist = client.get("/api/history").get_json()["uploads"]
    assert hist and hist[0]["filename"] == "9999.zip"
    # mixing a ZIP with loose tables is refused with a clear message
    bad = client.post("/api/analyze", data={"files": [(io.BytesIO(b"PK"), "x.zip"), (io.BytesIO(IN_CSV.encode()), "a.csv")]},
                      content_type="multipart/form-data")
    assert bad.status_code == 400 and "ZIP" in bad.get_json()["error"]

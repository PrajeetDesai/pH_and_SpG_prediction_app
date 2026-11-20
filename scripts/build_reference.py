"""
Extract the real reference data contained in the attached workbooks into data/reference/.

Outputs
  data/reference/batch_04267_steps.csv       - full MES step timeline of batch 04267 (the ONLY complete real batch)
  data/reference/batch_04267_steps.xlsx      - same, in the exact layout the plant exports (used as a sample upload)
  data/reference/batch_04380_materials.csv   - material actual/target rows of batch 04380 ('Colgate Report' sheet)
  data/reference/capability.csv   - per-metric Target / Ideal / capability min-max ('Twinthread Data' sheet)
  data/reference/phase_breakdown_steps.csv   - recipe step list with target times/quantities
"""
from __future__ import annotations
import re, sys, pathlib
import pandas as pd
import openpyxl

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "reference"
OUT.mkdir(parents=True, exist_ok=True)

STEP_COLS = ["Step", "Unit Code", "Unit / Equipment", "Procedure (Phase/Material)", "Operation", "Category",
             "Start Time", "End Time", "Duration (min)", "Target", "Actual", "Actual 2", "UOM", "Stage #"]


def batch_04267():
    wb = openpyxl.load_workbook(RAW / "CDC_PHASE_BREAKDOWN.xlsx", data_only=True)
    ws = wb["Batch_04267_Timings"]
    title = ws.cell(1, 1).value
    m = re.search(r"Batch\s+(\d+)\s*\(Train\s+([A-Z0-9]+),\s*Lot\s+([A-Z0-9]+)\)", title)
    batch_id, train, lot = m.groups()
    rows = []
    for r in ws.iter_rows(min_row=3, values_only=True):
        if r[0] is None:
            continue
        rows.append(list(r[:14]))
    df = pd.DataFrame(rows, columns=STEP_COLS)
    df.insert(0, "Batch ID", batch_id)
    df.insert(1, "Train", train)
    df.insert(2, "Lot", lot)
    df.to_csv(OUT / "batch_04267_steps.csv", index=False)
    # plant-layout xlsx: title row then header then rows (exactly like the source sheet)
    with pd.ExcelWriter(OUT / "batch_04267_steps.xlsx", engine="openpyxl") as xw:
        df[STEP_COLS].to_excel(xw, sheet_name="Batch_04267_Timings", index=False, startrow=1)
        xw.sheets["Batch_04267_Timings"].cell(1, 1).value = title
    print(f"batch {batch_id}: {len(df)} step records, train {train}, lot {lot}")
    return df


def batch_04380():
    wb = openpyxl.load_workbook(RAW / "Golden_Batch_Data.xlsx", data_only=True)
    ws = wb["Colgate Report"]
    rows = []
    for r in ws.iter_rows(min_row=4, values_only=True):
        if r[2] is None:
            continue
        rows.append({"Batch ID": "04380", "Source Table": r[2], "Unit Procedure": r[3], "Operation": r[4],
                     "Material Name": r[5], "Actual": r[6], "Target": r[7], "Difference": r[9]})
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "batch_04380_materials.csv", index=False)
    print(f"batch 04380: {len(df)} material rows")
    return df


def capability():
    wb = openpyxl.load_workbook(RAW / "Golden_Batch_Data.xlsx", data_only=True)
    ws = wb["Twinthread Data"]
    rows = []
    for r in ws.iter_rows(min_row=5, values_only=True):
        if r[1] is None:
            continue
        cap = str(r[9] or "").split("|")
        cap_min = cap[0].strip() if cap else None
        cap_max = cap[1].strip() if len(cap) > 1 else None
        rows.append({"Sr": r[1], "Unit": r[2], "Procedure": r[3], "Operation": r[4], "Phase": r[5], "Metric": r[6],
                     "Target": r[7], "Ideal": r[8], "Cap_Min": cap_min, "Cap_Max": cap_max})
    df = pd.DataFrame(rows)

    def num(x):
        if x is None:
            return None
        s = str(x).replace(",", "").replace("Kg", "").replace("C", "").replace("%", "").strip()
        if s in ("--", ""):
            return None
        try:
            return float(s)
        except ValueError:
            return None
    for c in ["Target", "Ideal", "Cap_Min", "Cap_Max"]:
        df[c + "_num"] = df[c].map(num)
    df.to_csv(OUT / "capability.csv", index=False)
    print(f"capability: {len(df)} metric rows")
    return df


def phase_breakdown():
    wb = openpyxl.load_workbook(RAW / "CDC_PHASE_BREAKDOWN.xlsx", data_only=True)
    ws = wb["CDC_PHASE_BREAKDOWN"]
    rows = []
    for r in ws.iter_rows(min_row=4, values_only=True):
        if r[2] is None:
            continue
        rows.append({"Group": r[1], "Unit": r[2], "Procedure": r[3], "Operation": r[4], "Code": r[5], "Description": r[6],
                     "Category": r[7], "From": r[8], "To": r[9], "Target_min": r[10], "Target_s": r[11], "Target_qty": r[12], "UOM": r[13]})
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "phase_breakdown_steps.csv", index=False)
    print(f"phase breakdown: {len(df)} recipe steps")
    return df


if __name__ == "__main__":
    batch_04267(); batch_04380(); capability(); phase_breakdown()
    print("reference data written to", OUT)

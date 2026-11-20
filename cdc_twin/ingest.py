"""
ZIP ingestion, file discovery, column mapping and data-quality validation.

Canonical step-record schema (one row per MES phase/material step, as exported by InBatch/MES):
    batch_id, train, lot, step, unit_code, unit, procedure, operation, category,
    start_time, end_time, duration_min, target, actual, actual2, uom, stage

Supported inputs inside the ZIP: .xlsx / .xlsm (every sheet is scanned), .csv.  A file may hold one batch
(batch id taken from a 'Batch ID' column, a title row such as 'Batch 04267 (Train INOCM3, Lot ...)', the sheet
name or the file name) or several batches (a 'Batch ID' column).  Anything else is listed as ignored.
"""
from __future__ import annotations
import io, os, re, zipfile, pathlib, hashlib
from dataclasses import dataclass, field
from typing import Optional
import numpy as np
import pandas as pd

from .knowledge import UNIT_SUFFIX, UNIT_NAME_HINTS, PHASE_CODES, EQUIPMENT

# Size limits are OFF (None) so that a whole plant history (thousands of batch folders, >0.5 GB) can be uploaded in one ZIP.
# Set a number to re-enable a limit. Path-traversal and zip-bomb (compression ratio) checks always stay on.
MAX_FILES = None
MAX_TOTAL_UNCOMPRESSED = None
MAX_SINGLE_FILE = None
SUPPORTED_EXT = {".xlsx", ".xlsm", ".csv"}

CANON = ["batch_id", "train", "lot", "step", "unit_code", "unit", "procedure", "operation", "category",
         "start_time", "end_time", "duration_min", "target", "actual", "actual2", "uom", "stage"]
REQUIRED = ["unit_code|unit", "procedure", "start_time", "actual"]   # 'a|b' = at least one of

# header aliases (lower-case, punctuation stripped)
ALIASES = {
    "batch_id": ["batch id", "batchid", "batch", "batch no", "batch number", "batch_id"],
    "train": ["train"], "lot": ["lot", "lot id", "lot no"],
    "step": ["step", "step no", "step #", "seq", "sequence", "sr no", "sr"],
    "unit_code": ["unit code", "unitcode", "unit id", "unit_code", "equipment code"],
    "unit": ["unit / equipment", "unit/equipment", "unit equipment", "equipment", "unit name", "vessel", "unit"],
    "procedure": ["procedure (phase/material)", "procedure phase/material", "procedure", "phase/material", "phase code",
                  "phase", "material", "procedure phase material"],
    "operation": ["operation", "description", "phase description", "step description"],
    "category": ["category", "type", "record type"],
    "start_time": ["start time", "start", "starttime", "start date time", "start datetime", "start_time", "begin"],
    "end_time": ["end time", "end", "endtime", "end date time", "end datetime", "end_time", "finish"],
    "duration_min": ["duration (min)", "duration(min)", "duration min", "duration", "duration_min", "minutes"],
    "target": ["target", "setpoint", "target qty", "target qty.", "sp", "target value"],
    "actual": ["actual", "actual 1", "actual qty", "actual qty.", "value", "pv", "actual value", "actual_1"],
    "actual2": ["actual 2", "actual2", "actual_2", "actual 2 (manual)", "manual actual"],
    "uom": ["uom", "unit of measure", "units", "unit of measurement", "eng unit"],
    "stage": ["stage #", "stage", "stage no", "stage_#"],
}


def _norm(h) -> str:
    s = str(h or "").strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def map_columns(columns) -> tuple[dict, list]:
    """Return {canonical: original_header} and the list of unmapped headers."""
    mapping, used, unmapped = {}, set(), []
    normed = {c: _norm(c) for c in columns}
    for canon, aliases in ALIASES.items():
        for c, n in normed.items():
            if c in used:
                continue
            if n in aliases:
                mapping[canon] = c
                used.add(c)
                break
    # a bare 'unit' header: decide whether it is a code or a name by content later
    for c in columns:
        if c not in used:
            unmapped.append(c)
    return mapping, unmapped


@dataclass
class Issue:
    severity: str          # error | warning | info
    code: str
    message: str
    batch_id: Optional[str] = None
    file: Optional[str] = None
    count: Optional[int] = None

    def to_dict(self):
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class IngestResult:
    records: pd.DataFrame
    issues: list = field(default_factory=list)
    files: list = field(default_factory=list)
    column_mapping: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)   # batch_id -> raw MES export tables {'in','process','detail','train'} for ttanomaly.py

    @property
    def batch_ids(self):
        return [] if self.records.empty else sorted(self.records["batch_id"].unique().tolist())

    def issues_for(self, batch_id=None, severity=None):
        out = [i for i in self.issues if (batch_id is None or i.batch_id in (None, batch_id))]
        if severity:
            out = [i for i in out if i.severity == severity]
        return out

    def to_dict(self):
        return {"files": self.files, "column_mapping": self.column_mapping, "batch_ids": self.batch_ids,
                "n_records": int(len(self.records)), "issues": [i.to_dict() for i in self.issues]}


# ----------------------------------------------------------------------------------------------
# ZIP handling
# ----------------------------------------------------------------------------------------------
def _safe_members(zf: zipfile.ZipFile):
    total = 0
    members = []
    infos = zf.infolist()
    if MAX_FILES is not None and len(infos) > MAX_FILES:
        raise ValueError(f"ZIP has {len(infos)} entries; limit is {MAX_FILES}")
    for info in infos:
        name = info.filename
        if info.is_dir():
            continue
        p = pathlib.PurePosixPath(name)
        if p.is_absolute() or ".." in p.parts:
            raise ValueError(f"unsafe path in ZIP: {name}")
        if MAX_SINGLE_FILE is not None and info.file_size > MAX_SINGLE_FILE:
            raise ValueError(f"{name} is {info.file_size/1e6:.0f} MB; single-file limit is {MAX_SINGLE_FILE/1e6:.0f} MB")
        total += info.file_size
        if MAX_TOTAL_UNCOMPRESSED is not None and total > MAX_TOTAL_UNCOMPRESSED:
            raise ValueError("ZIP uncompressed size exceeds limit")
        if info.compress_size and info.file_size / max(info.compress_size, 1) > 400:
            raise ValueError(f"{name}: suspicious compression ratio")
        members.append(info)
    return members


def _clean_dt(series) -> pd.Series:
    if series is None or (isinstance(series, pd.Series) and series.empty):
        return pd.Series(dtype="datetime64[ns]")
    s = series.astype(str).str.strip()
    s = s.str.replace(r"(\d+)(st|nd|rd|th)", r"\1", regex=True)
    s = s.str.replace(r"\s+at\s+", " ", regex=True)
    return pd.to_datetime(s, errors="coerce", format="mixed")


# ----------------------------------------------------------------------------------------------
# MES export table recognition — by file name first, by column headers when the file was renamed
# ----------------------------------------------------------------------------------------------
EXPORT_ROLES = {
    "batch":   ("Batch header",      "Batch Raw Details-Batch",   "batch id, train, lot, recipe"),
    "in":      ("Material charges",  "Batch Raw Details-In",      "every material added, target vs actual kg"),
    "out":     ("Transfers",         "Batch Raw Details-Out",     "vessel-to-vessel transfers"),
    "process": ("Process parameters","Batch Raw Details-Process", "quantities, vacuum, temperatures, QC releases"),
    "time":    ("Phase timings",     "Batch Time Detail-Summary", "run / hold times per unit procedure"),
    "detail":  ("Event log",         "Batch Raw Details-Detail",  "step start / end events, used for the time anomalies"),
    "quality_anomalies": ("Quality anomalies", "Batch Quality Anomalies Table", "reference only"),
    "time_anomalies":    ("Time anomalies",    "Batch Time Anomalies Table",    "reference only"),
}
_ROLE_BY_NAME = [("batch raw details-batch", "batch"), ("batch raw details-in", "in"), ("batch raw details-out", "out"),
                 ("batch raw details-process", "process"), ("batch raw details-detail", "detail"),
                 ("batch time detail", "time"), ("quality anomalies", "quality_anomalies"), ("time anomalies", "time_anomalies")]


def export_role_from_name(name: str) -> Optional[str]:
    low = pathlib.PurePosixPath(str(name)).name.lower()
    for key, role in _ROLE_BY_NAME:
        if key in low:
            return role
    return None


def export_role_from_columns(columns) -> Optional[str]:
    """Identify a MES export table from its header row alone (file names are often changed by users)."""
    cols = {str(c).strip().lower() for c in columns}
    if {"batch_log_id", "batch_id", "recipe_id"} <= cols:
        return "batch"
    if "parameter_id" in cols and "actual_value" in cols:
        return "process"
    if "material_name" in cols and "actual_qty" in cols:
        return "in" if ("mtrl_lot_id" in cols or "material_instance_id" in cols or "highdeviationvalue" in cols) else "out"
    if "action_cd" in cols or ({"code", "description", "phase_instance_id"} <= cols):
        return "detail"
    if {"starttime", "endtime", "metric", "value"} <= cols:
        return "time"
    if "property" in cols and "capability" in cols:
        return "quality_anomalies"
    if {"metric", "ideal", "value", "score", "phase"} <= cols:
        return "time_anomalies"
    return None


def read_table(raw: bytes, name: str) -> pd.DataFrame:
    """Read a CSV / Excel export table into a DataFrame (header on the first row). For Excel the first sheet with data
    is used; the sheet whose header looks like a MES export table wins when there are several."""
    ext = pathlib.PurePosixPath(str(name)).suffix.lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        xl = pd.ExcelFile(io.BytesIO(raw), engine="openpyxl")
        best = None
        for sheet in xl.sheet_names:
            df = xl.parse(sheet)
            if df.empty:
                continue
            df.columns = [str(c).strip() for c in df.columns]
            if export_role_from_columns(df.columns):
                return df
            best = best if best is not None else df
        return best if best is not None else pd.DataFrame()
    text = raw.decode("utf-8-sig", errors="replace")
    df = pd.read_csv(io.StringIO(text))
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _header_of(raw: bytes, name: str):
    """Cheap header peek used to recognise a renamed table without parsing the whole file."""
    ext = pathlib.PurePosixPath(str(name)).suffix.lower()
    try:
        if ext in (".xlsx", ".xlsm", ".xls"):
            xl = pd.ExcelFile(io.BytesIO(raw), engine="openpyxl")
            for sheet in xl.sheet_names:
                df = xl.parse(sheet, nrows=0)
                if len(df.columns):
                    r = export_role_from_columns(df.columns)
                    if r:
                        return list(df.columns)
            return []
        head = raw[:65536].decode("utf-8-sig", errors="replace").splitlines()[0] if raw else ""
        return [c.strip().strip('"') for c in head.split(",")]
    except Exception:
        return []


def export_role(name: str, raw: Optional[bytes] = None) -> Optional[str]:
    role = export_role_from_name(name)
    if role is None and raw is not None and pathlib.PurePosixPath(str(name)).suffix.lower() in SUPPORTED_EXT | {".xls"}:
        role = export_role_from_columns(_header_of(raw, name))
    return role


def _member_roles(zf: zipfile.ZipFile, members) -> dict:
    """{ZipInfo.filename: role} for every member that is a MES export table (by name, else by headers)."""
    out = {}
    for m in members:
        ext = pathlib.PurePosixPath(m.filename).suffix.lower()
        if ext not in SUPPORTED_EXT | {".xls"}:
            continue
        role = export_role_from_name(m.filename)
        if role is None:
            try:
                role = export_role_from_columns(_header_of(zf.read(m), m.filename))
            except Exception:
                role = None
        if role:
            out[m.filename] = role
    return out


def _is_export_zip(members, zf: Optional[zipfile.ZipFile] = None) -> bool:
    for m in members:
        if export_role_from_name(m.filename) in ("batch", "in", "out", "process", "time", "detail"):
            return True
    if zf is not None:
        return any(r in ("batch", "in", "out", "process", "time") for r in _member_roles(zf, members).values())
    return False


def bundle_files(files: list, batch_hint: Optional[str] = None) -> tuple[bytes, str]:
    """Bundle loose export files [(name, bytes), ...] into one in-memory ZIP so that the normal upload pipeline
    (discover → read_zip → analyse) handles them unchanged. Returns (zip_bytes, suggested_zip_name)."""
    batch_id = None
    for name, raw in files:
        if export_role(name, raw) == "batch":
            try:
                df = read_table(raw, name)
                if not df.empty and "Batch_ID" in df.columns and pd.notna(df["Batch_ID"].iloc[0]):
                    batch_id = str(df["Batch_ID"].iloc[0]).strip()
            except Exception:
                pass
    hint = re.sub(r"[^A-Za-z0-9._-]+", "_", str(batch_hint or "")).strip("_") or None
    label = batch_id or hint
    if not label:
        stems = [re.sub(r"[^A-Za-z0-9]+", "_", pathlib.PurePosixPath(n).stem).strip("_") for n, _ in files]
        pref = os.path.commonprefix(stems).strip("_-")
        label = pref if len(pref) >= 3 else f"batch_{len(files)}_files"
    # Without a header table the parser names the batch after the folder, so a user-supplied batch id becomes the folder.
    folder = f"{hint}/" if (hint and not batch_id) else ""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, raw in files:
            z.writestr(folder + pathlib.PurePosixPath(name).name, raw)
    return buf.getvalue(), f"{label}.zip"


def _parse_export_zip(zf: zipfile.ZipFile, members: list[zipfile.ZipInfo]) -> IngestResult:
    groups: dict[str, list[zipfile.ZipInfo]] = {}
    for info in members:
        p = pathlib.PurePosixPath(info.filename)
        folder = p.parts[0] if len(p.parts) > 1 else ""
        groups.setdefault(folder, []).append(info)

    all_frames, all_issues, all_files = [], [], []
    all_raw = {}
    roles = _member_roles(zf, members)

    for folder, infos in groups.items():
        info_map = {pathlib.PurePosixPath(i.filename).name: i for i in infos}
        batch_id = folder or "Batch"
        train, lot = None, None

        def pick(role):
            return next((i for i in infos if roles.get(i.filename) == role), None)

        def table(info):
            return read_table(zf.read(info), info.filename)

        b_info = pick("batch")
        if b_info:
            try:
                df_b = table(b_info)
                if not df_b.empty:
                    if "Batch_ID" in df_b and pd.notna(df_b["Batch_ID"].iloc[0]):
                        batch_id = str(df_b["Batch_ID"].iloc[0]).strip()
                    if "Train_ID" in df_b and pd.notna(df_b["Train_ID"].iloc[0]):
                        train = str(df_b["Train_ID"].iloc[0]).strip()
                    if "Lot_ID" in df_b and pd.notna(df_b["Lot_ID"].iloc[0]):
                        lot = str(df_b["Lot_ID"].iloc[0]).strip()
                all_files.append({"name": b_info.filename, "status": "parsed", "batches": [batch_id], "rows": len(df_b)})
            except Exception as e:
                all_files.append({"name": b_info.filename, "status": "error", "reason": str(e)})

        batch_frames = []

        in_info = pick("in")
        if in_info:
            try:
                df_in = table(in_info)
                if not df_in.empty:
                    dt = _clean_dt(df_in["DateTime"]) if "DateTime" in df_in else _clean_dt(df_in.get("DateTimeUTC"))
                    mats = pd.DataFrame({
                        "batch_id": batch_id, "train": train, "lot": lot,
                        "step": range(1, len(df_in) + 1),
                        "unit_code": df_in.get("UnitOrConnection"),
                        "unit": None,
                        "procedure": df_in.get("Material_Name"),
                        "operation": "Material Charging",
                        "category": "Charge",
                        "start_time": dt, "end_time": dt,
                        "duration_min": 0.0,
                        "target": df_in["Target_Qty"].map(_to_num) if "Target_Qty" in df_in else np.nan,
                        "actual": df_in["Actual_Qty"].map(_to_num) if "Actual_Qty" in df_in else np.nan,
                        "actual2": None,
                        "uom": df_in.get("UnitOfMeasure", "Kg"),
                        "stage": None,
                    })
                    batch_frames.append(mats)
                    all_files.append({"name": in_info.filename, "status": "parsed", "batches": [batch_id], "rows": len(df_in)})
            except Exception as e:
                all_files.append({"name": in_info.filename, "status": "error", "reason": str(e)})

        out_info = pick("out")
        if out_info:
            try:
                df_out = table(out_info)
                if not df_out.empty:
                    dt = _clean_dt(df_out["DateTime"]) if "DateTime" in df_out else _clean_dt(df_out.get("DateTimeUTC"))
                    outs = pd.DataFrame({
                        "batch_id": batch_id, "train": train, "lot": lot,
                        "step": range(500, 500 + len(df_out)),
                        "unit_code": df_out.get("UnitOrConnection"),
                        "unit": df_out.get("UnitProcedure_ID"),
                        "procedure": df_out.get("Material_Name"),
                        "operation": df_out.get("Operation_ID"),
                        "category": "Transfer",
                        "start_time": dt, "end_time": dt,
                        "duration_min": 0.0,
                        "target": df_out["Target_Qty"].map(_to_num) if "Target_Qty" in df_out else np.nan,
                        "actual": df_out["Actual_Qty"].map(_to_num) if "Actual_Qty" in df_out else np.nan,
                        "actual2": None,
                        "uom": df_out.get("UnitOfMeasure", "Kg"),
                        "stage": None,
                    })
                    batch_frames.append(outs)
                    all_files.append({"name": out_info.filename, "status": "parsed", "batches": [batch_id], "rows": len(df_out)})
            except Exception as e:
                all_files.append({"name": out_info.filename, "status": "error", "reason": str(e)})

        pr_info = pick("process")
        if pr_info:
            try:
                df_pr = table(pr_info)
                if not df_pr.empty:
                    param_col = df_pr.get("Parameter_ID", pd.Series(index=df_pr.index, dtype=str)).fillna("")
                    phase_col = df_pr.get("Phase_ID", pd.Series(index=df_pr.index, dtype=str)).fillna("")
                    # Keep actual process parameters (QTY, QTY2, QTY3) or quality releases (PHC, SPG, CNF, LOT), exclude vessel weights / status tags
                    mask = (param_col.isin(["QTY", "QTY2", "QTY3"]) | phase_col.isin(["PHC", "SPG", "CNF", "LOT"])) & ~param_col.isin(["ENDWGT", "STARTWGT", "CHANGE", "DEADBAND"])
                    sub_pr = df_pr[mask].copy()
                    dt = _clean_dt(sub_pr["DateTime"]) if "DateTime" in sub_pr else _clean_dt(sub_pr.get("DateTimeUTC"))
                    op = sub_pr.get("Operation_ID")
                    if op is None or op.isna().all():
                        op = sub_pr.get("UnitProcedure_ID")
                    else:
                        op = op.fillna(sub_pr.get("UnitProcedure_ID"))
                    procs = pd.DataFrame({
                        "batch_id": batch_id, "train": train, "lot": lot,
                        "step": range(100, 100 + len(sub_pr)),
                        "unit_code": sub_pr.get("UnitOrConnection"),
                        "unit": None,
                        "procedure": sub_pr.get("Phase_ID"),
                        "operation": op,
                        "category": "Process",
                        "start_time": dt, "end_time": dt,
                        "duration_min": None,
                        "target": sub_pr["Target_Value"].map(_to_num) if "Target_Value" in sub_pr else np.nan,
                        "actual": sub_pr["Actual_Value"].map(_to_num) if "Actual_Value" in sub_pr else np.nan,
                        "actual2": None,
                        "uom": sub_pr.get("UnitOfMeasure"),
                        "stage": None,
                    })
                    batch_frames.append(procs)
                    all_files.append({"name": pr_info.filename, "status": "parsed", "batches": [batch_id], "rows": len(sub_pr)})
            except Exception as e:
                all_files.append({"name": pr_info.filename, "status": "error", "reason": str(e)})

        t_info = pick("time")
        if t_info:
            try:
                df_t = table(t_info)
                if not df_t.empty:
                    st = pd.to_datetime(df_t.get("startTime"), errors="coerce", format="mixed")
                    et = pd.to_datetime(df_t.get("endTime"), errors="coerce", format="mixed")
                    times = pd.DataFrame({
                        "batch_id": batch_id, "train": train, "lot": lot,
                        "step": range(1000, 1000 + len(df_t)),
                        "unit_code": None,
                        "unit": df_t.get("unit"),
                        "procedure": df_t.get("procedure"),
                        "operation": df_t.get("metric"),
                        "category": "Timing",
                        "start_time": st, "end_time": et,
                        "duration_min": df_t["value"].map(_to_num) if "value" in df_t else np.nan,
                        "target": df_t["ideal"].map(_to_num) if "ideal" in df_t else np.nan,
                        "actual": df_t["value"].map(_to_num) if "value" in df_t else np.nan,
                        "actual2": None,
                        "uom": "min",
                        "stage": None,
                    })
                    batch_frames.append(times)
                    all_files.append({"name": t_info.filename, "status": "parsed", "batches": [batch_id], "rows": len(df_t)})
            except Exception as e:
                all_files.append({"name": t_info.filename, "status": "error", "reason": str(e)})

        # raw tables kept as they are for the anomaly tables (cdc_twin/ttanomaly.py)
        raw_tabs = {"train": train}
        for role in ("in", "process", "detail"):
            r_info = pick(role)
            if r_info is not None:
                try:
                    raw_tabs[role] = table(r_info)
                except Exception:   # noqa
                    pass
        all_raw[batch_id] = raw_tabs

        for name, i in info_map.items():
            if i not in (b_info, in_info, out_info, pr_info, t_info):
                r = roles.get(i.filename)
                if r == "detail" and raw_tabs.get("detail") is not None:
                    all_files.append({"name": i.filename, "status": "parsed", "batches": [batch_id], "rows": len(raw_tabs["detail"])})
                    continue
                reason = f"{EXPORT_ROLES[r][0]} — {EXPORT_ROLES[r][2]}" if r in EXPORT_ROLES else "not a recognised MES export table (name or headers)"
                all_files.append({"name": i.filename, "status": "ignored", "reason": reason})

        present = {r for r, i in (("batch", b_info), ("in", in_info), ("out", out_info), ("process", pr_info), ("time", t_info)) if i is not None}
        missing = [r for r in ("in", "process", "out", "time", "batch") if r not in present]
        if batch_frames and missing:
            names = ", ".join(f"{EXPORT_ROLES[r][0]} ({EXPORT_ROLES[r][1]})" for r in missing)
            sev = "warning" if ({"in", "process"} & set(missing)) else "info"
            all_issues.append(Issue(sev, "MISSING_TABLE", f"{len(missing)} MES export table(s) not supplied: {names}. "
                                    + ("Material charges / process parameters drive most of the prediction — add them if available."
                                       if sev == "warning" else "The analysis uses what was supplied."), batch_id=batch_id))

        if batch_frames:
            df_batch = pd.concat(batch_frames, ignore_index=True)
            df_batch["equipment"] = [resolve_equipment(uc, un) for uc, un in zip(df_batch["unit_code"], df_batch["unit"])]
            df_batch["code"] = [classify_code(p, o, c) for p, o, c in zip(df_batch["procedure"], df_batch["operation"], df_batch["category"])]
            non_mat_uoms = {"min", "s", "sec", "second", "minute", "hr", "hour", "c", "degc", "mmhg", "%"}
            df_batch["is_material"] = df_batch["code"].isin(["ADD", "XFR"]) & ~df_batch["category"].fillna("").str.lower().str.contains("timing|time") & ~df_batch["uom"].fillna("").astype(str).str.lower().isin(non_mat_uoms)
            df_batch = df_batch.sort_values(["start_time", "step"], na_position="last", kind="stable").reset_index(drop=True)
            all_frames.append(df_batch)

    if not all_frames:
        all_issues.append(Issue("error", "NO_DATA", "No valid batch records could be constructed from MES export tables in the ZIP."))
        return IngestResult(pd.DataFrame(columns=CANON), all_issues, all_files, {})

    combined = pd.concat(all_frames, ignore_index=True)
    out = IngestResult(combined, all_issues, all_files, {"export": "mapped from MES export tables"}, all_raw)
    validate(out)
    return out


def read_zip(path_or_bytes) -> IngestResult:
    """Open a ZIP (path or bytes), parse every supported file, return canonical records + validation issues."""
    if isinstance(path_or_bytes, (str, os.PathLike)):
        zf = zipfile.ZipFile(path_or_bytes)
    else:
        zf = zipfile.ZipFile(io.BytesIO(path_or_bytes))
    with zf:
        members = _safe_members(zf)
        if _is_export_zip(members, zf):
            return _parse_export_zip(zf, members)
        frames, issues, files, mapping_all = [], [], [], {}
        for info in members:
            name = info.filename
            base = pathlib.PurePosixPath(name).name
            ext = pathlib.PurePosixPath(name).suffix.lower()
            if base.startswith("._") or "__MACOSX" in name:
                continue
            if ext not in SUPPORTED_EXT:
                files.append({"name": name, "status": "ignored", "reason": f"unsupported type '{ext or 'none'}' (supported: xlsx, xlsm, csv)"})
                continue
            raw = zf.read(info)
            try:
                res = parse_file(raw, base)
            except Exception as e:   # noqa
                files.append({"name": name, "status": "error", "reason": str(e)})
                issues.append(Issue("error", "FILE_PARSE", f"{name}: {e}", file=name))
                continue
            if res.records.empty:
                files.append({"name": name, "status": "ignored", "reason": "no recognisable step-record table found"})
                continue
            files.append({"name": name, "status": "parsed", "batches": res.batch_ids, "rows": int(len(res.records)),
                          "column_mapping": res.column_mapping})
            mapping_all[name] = res.column_mapping
            frames.append(res.records)
            issues.extend(res.issues)
    if not frames:
        issues.append(Issue("error", "NO_DATA", "No supported batch data file was found in the ZIP."))
        return IngestResult(pd.DataFrame(columns=CANON), issues, files, mapping_all)
    df = pd.concat(frames, ignore_index=True)
    out = IngestResult(df, issues, files, mapping_all)
    validate(out)
    return out


def read_path(path) -> IngestResult:
    """Convenience: a single xlsx/csv file or a ZIP."""
    path = pathlib.Path(path)
    if path.suffix.lower() == ".zip":
        return read_zip(path)
    res = parse_file(path.read_bytes(), path.name)
    validate(res)
    return res


def discover_batch_sources(path_or_bytes, root_filename: str = "upload.zip") -> list[dict]:
    """
    Discover and isolate all individual batch files/packages within an upload.
    Supports:
      1. Parent ZIP containing multiple nested .zip files (e.g. 100, 200, 1000 batch zips).
      2. MES export ZIP containing multiple batch subfolders (e.g. 3533/, 3597/, ...).
      3. ZIP containing multiple individual .xlsx/.xlsm/.csv batch files.
      4. Single-batch ZIP or standalone spreadsheet/CSV file.
    Returns list of dicts: {'name': str, 'filename': str, 'data': bytes, 'type': 'zip'|'file', 'ext': str}
    """
    if isinstance(path_or_bytes, (str, pathlib.Path)):
        p = pathlib.Path(path_or_bytes)
        root_filename = p.name
        data = p.read_bytes()
    elif isinstance(path_or_bytes, (bytes, bytearray)):
        data = bytes(path_or_bytes)
    elif hasattr(path_or_bytes, "read"):
        data = path_or_bytes.read()
    else:
        raise ValueError(f"Unsupported path_or_bytes type: {type(path_or_bytes)}")

    is_zip = root_filename.lower().endswith(".zip") or (len(data) >= 4 and data[:4] == b"PK\x03\x04")
    if not is_zip:
        ext = pathlib.PurePosixPath(root_filename).suffix.lower()
        return [{"name": pathlib.PurePosixPath(root_filename).stem, "filename": root_filename, "data": data, "type": "file", "ext": ext}]

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except Exception:
        ext = pathlib.PurePosixPath(root_filename).suffix.lower()
        return [{"name": pathlib.PurePosixPath(root_filename).stem, "filename": root_filename, "data": data, "type": "file", "ext": ext}]

    valid_members = [
        m for m in zf.infolist()
        if not m.is_dir()
        and not m.filename.startswith("__MACOSX")
        and not pathlib.PurePosixPath(m.filename).name.startswith("._")
    ]

    # 1. Nested ZIP files
    zip_members = [m for m in valid_members if m.filename.lower().endswith(".zip")]
    if len(zip_members) >= 1:
        sources = []
        for m in sorted(zip_members, key=lambda x: x.filename):
            fn = pathlib.PurePosixPath(m.filename).name
            sources.append({
                "name": pathlib.PurePosixPath(m.filename).stem,
                "filename": fn,
                "data": zf.read(m),
                "type": "zip",
                "ext": ".zip"
            })
        return sources

    # 2. Multiple MES export folders (tables recognised by name, or by their headers when renamed)
    tt_roles = _member_roles(zf, valid_members)
    is_tt = any(r in ("batch", "in", "out", "process", "time", "detail") for r in tt_roles.values())
    if is_tt:
        # group by batch folder; folders shared by every file (a zipped export folder: CDC_AUG/26061609-03300/...)
        # are skipped first, otherwise the whole export would land in one group and be read as a single batch
        parts = [pathlib.PurePosixPath(m.filename).parts for m in valid_members]
        lead = 0
        while all(len(p) > lead + 1 for p in parts) and len({p[lead] for p in parts}) == 1:
            lead += 1
        folder_groups = {}
        for m, p in zip(valid_members, parts):
            rest = p[lead:]
            folder = rest[0] if len(rest) > 1 else ""
            folder_groups.setdefault(folder, []).append(m)

        valid_folders = {f: mems for f, mems in folder_groups.items() if any(x.filename in tt_roles for x in mems)}
        if len(valid_folders) > 1:
            sources = []
            for folder, mems in sorted(valid_folders.items(), key=lambda x: x[0]):
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as mini_zf:
                    for mem in mems:
                        mini_zf.writestr(pathlib.PurePosixPath(mem.filename).name, zf.read(mem))
                sources.append({
                    "name": folder or "Batch",
                    "filename": f"{folder}.zip" if folder else f"{root_filename}",
                    "data": buf.getvalue(),
                    "type": "zip",
                    "ext": ".zip"
                })
            return sources

    # 3. Multiple spreadsheet / CSV files
    data_members = [m for m in valid_members if pathlib.PurePosixPath(m.filename).suffix.lower() in (".xlsx", ".xlsm", ".csv")]
    if len(data_members) > 1 and not is_tt:
        sources = []
        for m in sorted(data_members, key=lambda x: x.filename):
            sources.append({
                "name": pathlib.PurePosixPath(m.filename).stem,
                "filename": pathlib.PurePosixPath(m.filename).name,
                "data": zf.read(m),
                "type": "file",
                "ext": pathlib.PurePosixPath(m.filename).suffix.lower()
            })
        return sources

    # 4. Single batch archive
    return [{"name": pathlib.PurePosixPath(root_filename).stem, "filename": root_filename, "data": data, "type": "zip", "ext": ".zip"}]



# ----------------------------------------------------------------------------------------------
# File / sheet parsing
# ----------------------------------------------------------------------------------------------
_TITLE_RE = re.compile(r"batch\s*(?:id|no\.?|#)?\s*[:\-]?\s*([A-Za-z0-9\-_]+)", re.I)
_TRAIN_RE = re.compile(r"train\s*[:\-]?\s*([A-Za-z0-9\-_]+)", re.I)
_LOT_RE = re.compile(r"lot\s*[:\-]?\s*([A-Za-z0-9\-_]+)", re.I)


def parse_file(raw: bytes, name: str) -> IngestResult:
    ext = pathlib.PurePosixPath(name).suffix.lower()
    frames, issues, mapping = [], [], {}
    if ext == ".csv":
        text = raw.decode("utf-8-sig", errors="replace")
        tbl, title = _frame_from_text_csv(text)
        f, iss, mp = _canonicalise(tbl, title, name, sheet=None)
        frames.append(f); issues += iss; mapping["csv"] = mp
    else:
        xl = pd.ExcelFile(io.BytesIO(raw), engine="openpyxl")
        for sheet in xl.sheet_names:
            tbl = xl.parse(sheet, header=None, dtype=object)
            if tbl.empty:
                continue
            hdr_row, title = _find_header_row(tbl)
            if hdr_row is None:
                continue
            body = tbl.iloc[hdr_row + 1:].copy()
            body.columns = [str(c).strip() if c is not None and str(c) != "nan" else f"col{i}" for i, c in enumerate(tbl.iloc[hdr_row])]
            body = body.dropna(how="all")
            f, iss, mp = _canonicalise(body, title, name, sheet=sheet)
            if not f.empty:
                frames.append(f); issues += iss; mapping[sheet] = mp
    if not frames:
        return IngestResult(pd.DataFrame(columns=CANON), issues, [], mapping)
    df = pd.concat(frames, ignore_index=True)
    return IngestResult(df, issues, [], mapping)


def _frame_from_text_csv(text: str):
    lines = text.splitlines()
    # a title line before the header is allowed
    title = None
    start = 0
    for i, line in enumerate(lines[:10]):
        mp, _ = map_columns([c.strip().strip('"') for c in line.split(",")])
        if len(mp) >= 4:
            start = i
            break
        if line.strip():
            title = (title or "") + " " + line
    tbl = pd.read_csv(io.StringIO("\n".join(lines[start:])), dtype=object)
    return tbl, title


def _find_header_row(tbl: pd.DataFrame):
    title = None
    for i in range(min(15, len(tbl))):
        row = [str(v) for v in tbl.iloc[i].tolist() if v is not None and str(v) != "nan"]
        mp, _ = map_columns(row)
        if len(mp) >= 4:
            return i, title
        if row:
            title = (title or "") + " " + " ".join(row)
    return None, title


def _to_num(x):
    if x is None:
        return np.nan
    if isinstance(x, (int, float, np.integer, np.floating)):
        return float(x)
    s = str(x).strip().replace(",", "")
    if s in ("", "nan", "None", "-", "--", "—"):
        return np.nan
    m = re.match(r"^[-+]?\d*\.?\d+(e[-+]?\d+)?", s, re.I)
    return float(m.group(0)) if m else np.nan


def _canonicalise(tbl: pd.DataFrame, title, fname, sheet):
    mapping, unmapped = map_columns(list(tbl.columns))
    issues = []
    if not any(k in mapping for k in ("unit_code", "unit")) or "procedure" not in mapping or "start_time" not in mapping:
        return pd.DataFrame(columns=CANON), issues, mapping
    df = pd.DataFrame()
    for canon in CANON:
        df[canon] = tbl[mapping[canon]] if canon in mapping else np.nan
    df = df.dropna(subset=["procedure"], how="all")
    df = df[~df["procedure"].astype(str).str.strip().isin(["", "nan"])]
    if df.empty:
        return pd.DataFrame(columns=CANON), issues, mapping
    # a lone 'unit' column may actually hold codes (M3331) -> copy
    if "unit_code" not in mapping and "unit" in mapping:
        if df["unit"].astype(str).str.match(r"^[A-Z]{1,2}-?\d{3,4}$").mean() > 0.6:
            df["unit_code"] = df["unit"]
    # batch id
    where = f"{fname}" + (f" [{sheet}]" if sheet else "")
    if df["batch_id"].isna().all():
        bid = None
        for src in (title, sheet, fname):
            if src:
                m = _TITLE_RE.search(str(src))
                if m and m.group(1).lower() not in ("recipe", "data", "timings", "time", "times", "raw", "quality", "detail", "summary", "anomalies", "table"):
                    bid = m.group(1); break
        if bid is None:
            bid = pathlib.PurePosixPath(fname).stem + (f"_{sheet}" if sheet else "")
            issues.append(Issue("warning", "BATCH_ID_FROM_FILENAME", f"{where}: no batch id column or title; using '{bid}'", batch_id=bid, file=fname))
        df["batch_id"] = bid
    df["batch_id"] = df["batch_id"].astype(str).str.strip()
    if title:
        if df["train"].isna().all():
            m = _TRAIN_RE.search(str(title)); df["train"] = m.group(1) if m else np.nan
        if df["lot"].isna().all():
            m = _LOT_RE.search(str(title)); df["lot"] = m.group(1) if m else np.nan
    for c in ("step", "duration_min", "target", "actual", "actual2", "stage"):
        df[c] = df[c].map(_to_num)
    for c in ("start_time", "end_time"):
        df[c] = pd.to_datetime(df[c], errors="coerce", format="mixed")
    for c in ("unit_code", "unit", "procedure", "operation", "category", "uom", "train", "lot"):
        df[c] = df[c].astype(object).where(df[c].notna(), None)
        df[c] = df[c].map(lambda v: str(v).strip() if v is not None else None)
    df["source_file"] = fname
    df["source_sheet"] = sheet
    df["equipment"] = [resolve_equipment(uc, un) for uc, un in zip(df["unit_code"], df["unit"])]
    df["code"] = [classify_code(p, op, cat) for p, op, cat in zip(df["procedure"], df["operation"], df["category"])]
    non_mat_uoms = {"min", "s", "sec", "second", "minute", "hr", "hour", "c", "degc", "mmhg", "%"}
    df["is_material"] = df["code"].isin(["ADD", "XFR"]) & ~df["category"].fillna("").str.lower().str.contains("timing|time") & ~df["uom"].fillna("").astype(str).str.lower().isin(non_mat_uoms)
    if unmapped:
        issues.append(Issue("info", "UNMAPPED_COLUMNS", f"{where}: columns not used: {unmapped}", file=fname))
    return df, issues, mapping


VESSEL_MAP = {
    "131": "T-131", "331": "T-131",
    "135": "T-135", "335": "T-135",
    "110": "BD-110",
    "133": "T-133", "333": "T-133",
    "134": "T-134", "334": "T-134",
    "153": "T-153", "353": "T-153",
    "143": "T-343", "343": "T-343",
    "142": "T-342", "342": "T-342",
    "147": "T-347", "347": "T-347",
    "148": "T-148",
    "150": "T-150",
    "145": "T-345", "345": "T-345",
    "141": "T-141",
}


PREFIX_MAP = {
    "31": "T-131", "35": "T-135", "10": "BD-110", "33": "T-133", "34": "T-134",
    "53": "T-153", "43": "T-343", "42": "T-342", "47": "T-347", "48": "T-148",
    "50": "T-150", "45": "T-345", "41": "T-141"
}


def resolve_equipment(unit_code, unit_name) -> Optional[str]:
    """Map a unit code (M3331 / T-331 / T-131 / M1131903 / M1153142) or a unit name to the equipment key in knowledge.EQUIPMENT."""
    if unit_code:
        s_str = str(unit_code).strip()
        # Direct regex match for InBatch: M11<dest_2digits>... or M33<dest_2digits>...
        m = re.match(r"^[MTmt](\d{2})(\d{2})", s_str)
        if m and m.group(2) in PREFIX_MAP:
            return PREFIX_MAP[m.group(2)]

    if unit_name:
        low = str(unit_name).lower()
        if "liyuan" in low or "mixer" in low:
            return "T-153"
        if "gel" in low:
            return "T-133"
        if "flavor mixing" in low:
            return "T-345"
        if "transfer cream" in low or "drop tank" in low:
            return "T-141"
        for hint, key in UNIT_NAME_HINTS:
            if hint in low:
                return key

    if unit_code:
        s_str = str(unit_code).strip()
        for num, eq in VESSEL_MAP.items():
            if num in s_str:
                return eq
        m2 = re.search(r"(\d{2,4})\s*$", s_str.split("(")[0].strip())
        if m2:
            suf = m2.group(1)[-2:]
            if suf in UNIT_SUFFIX:
                return UNIT_SUFFIX[suf]

    return None


def classify_code(procedure, operation, category) -> str:
    """Return the ISA-88 phase code (STR, TIM, ...) or 'ADD'/'XFR' for material records."""
    p = (procedure or "").strip()
    if p.upper() in PHASE_CODES and len(p) <= 4:
        return p.upper()
    cat = (category or "").lower()
    op = (operation or "").lower()
    if "timing" in cat or "time" in cat:
        return "TIM"
    if "transfer" in cat or "material transfer" in op or "output" in p.lower():
        return "XFR"
    if "charge" in cat or "charging" in op or cat in ("material", "dosing", "addition"):
        return "ADD"
    # unknown procedure text that is not a code -> default UNK unless explicit material indicator
    return "ADD" if (cat in ("material", "dosing", "charge", "transfer") or "charge" in op or "add" in op) else ("TIM" if "duration" in op or "time" in op else "UNK")


# ----------------------------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------------------------
def validate(res: IngestResult):
    df = res.records
    if df.empty:
        return
    for bid, g in df.groupby("batch_id", sort=False):
        n = len(g)
        # timestamps
        bad_ts = g["start_time"].isna().sum()
        if bad_ts:
            res.issues.append(Issue("error" if bad_ts == n else "warning", "BAD_START_TIME",
                                    f"{bad_ts} of {n} records have an unparseable start time", bid, count=int(bad_ts)))
        neg = (g["end_time"] < g["start_time"]).sum()
        if neg:
            res.issues.append(Issue("warning", "END_BEFORE_START", f"{neg} records end before they start", bid, count=int(neg)))
        both = g.dropna(subset=["start_time", "end_time", "duration_min"])
        if len(both):
            calc = (both["end_time"] - both["start_time"]).dt.total_seconds() / 60.0
            mism = (np.abs(calc - both["duration_min"]) > 1.0).sum()
            if mism:
                res.issues.append(Issue("warning", "DURATION_MISMATCH",
                                        f"{mism} records: logged duration differs >1 min from end-start", bid, count=int(mism)))
        # duplicates
        key = ["unit_code", "procedure", "start_time", "target", "actual"]
        dup = g.duplicated(subset=key).sum()
        if dup:
            res.issues.append(Issue("warning", "DUPLICATE_RECORDS", f"{dup} duplicate step records (same unit, step, start, target, actual)", bid, count=int(dup)))
        # unknown equipment
        unk = g["equipment"].isna().sum()
        if unk:
            names = g.loc[g["equipment"].isna(), "unit_code"].dropna().unique().tolist()[:5]
            res.issues.append(Issue("warning", "UNKNOWN_UNIT", f"{unk} records from unrecognised units {names}", bid, count=int(unk)))
        # material records without actual
        mat = g[g["is_material"]]
        miss = mat["actual"].isna().sum()
        if miss:
            res.issues.append(Issue("warning", "MISSING_ACTUAL", f"{miss} material charge/transfer records have no actual quantity", bid, count=int(miss)))
        # out-of-order timestamps within a unit (strictly non-monotone step numbers)
        if g["step"].notna().any():
            gg = g.dropna(subset=["step", "start_time"]).sort_values("step")
            if (gg["start_time"].diff().dt.total_seconds() < -3600).any():
                res.issues.append(Issue("info", "NON_CHRONOLOGICAL_STEPS", "step numbering is not chronological for some records (parallel units are normal)", bid))
        # time span sanity
        span_h = (g["end_time"].max() - g["start_time"].min()).total_seconds() / 3600 if g["end_time"].notna().any() else np.nan
        if span_h is not np.nan and span_h > 12:
            res.issues.append(Issue("warning", "LONG_SPAN", f"records span {span_h:.1f} h - check for merged batches or wrong timestamps", bid))
        res.issues.append(Issue("info", "RECORDS", f"{n} step records, {int(g['is_material'].sum())} material records, "
                                f"{g['equipment'].nunique()} units, span {span_h:.2f} h", bid))


def fingerprint(df: pd.DataFrame) -> str:
    return hashlib.sha1(pd.util.hash_pandas_object(df.astype(str), index=False).values).hexdigest()[:12]

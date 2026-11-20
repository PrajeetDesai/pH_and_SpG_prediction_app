"""
Live link to the plant's batch-history database (read-only) - the second way to get a batch into the dashboard.

Uploading export files stays exactly as it is.  In live mode the same MES tables are read straight from the
database: the batch header, the material charges (In), the transfers (Out), the process parameters and the event
log (Detail), plus the phase-timing summary when the database has one.  Every table is written back as the export
CSV file the upload pipeline already reads, so a live batch goes through exactly the same analysis as an uploaded
one: the prediction models and every rule stay unchanged, only the source of the tables is different.

Connection kinds
    mssql   SQL Server through ODBC (pyodbc): server, database, Windows sign-in or a SQL login
    odbc    any other database through a full ODBC connection string
    sqlite  a local SQLite file - the demo database (build_demo / DemoPlayer below, scripts/live_demo_db.py)

Watching
    LiveRunner checks the newest batches every `poll_seconds`.  A batch is analysed again only when its tables
    changed (more rows or a later time stamp), and it keeps one entry in the batch history that is updated in place.

Safety
    * only the SELECT statements written in this file are sent; table and column names are checked and quoted
    * SQL Server is asked for a read-only connection (ApplicationIntent=ReadOnly, read-only access mode)
    * the password is never written to disk: it lives in memory while the server runs, or comes from the
      environment variable CDC_LIVE_PASSWORD
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import threading
import time
import traceback
import zipfile
import io
from typing import Callable, Optional

import pandas as pd

from .ingest import bundle_files, read_table, export_role

ROLES = ("batch", "in", "out", "process", "detail", "time")
LABEL = {"batch": "Batch header", "in": "Material charges", "out": "Transfers", "process": "Process parameters",
         "detail": "Event log", "time": "Phase timings"}
EXPORT_FILE = {"batch": "Batch Raw Details-Batch", "in": "Batch Raw Details-In", "out": "Batch Raw Details-Out",
               "process": "Batch Raw Details-Process", "detail": "Batch Raw Details-Detail", "time": "Batch Time Detail-Summary"}
# the standard batch-history tables of the MES; every name can be changed in the settings
DEFAULT_TABLES = {"batch": "BatchIdLog", "in": "MaterialInput", "out": "MaterialOutput", "process": "ProcessVar",
                  "detail": "BatchDetail", "time": ""}
REQUIRED_ROLES = ("batch", "in", "process")          # without these three the prediction cannot run
OPTIONAL_ROLES = ("out", "detail", "time")
# columns each table needs (export spelling - the database may spell them differently, see _norm and ALIASES)
NEEDS = {"batch": ["Batch_ID", "Batch_Log_ID"], "in": ["Batch_Log_ID", "Material_Name", "Actual_Qty", "Target_Qty"],
         "out": ["Batch_Log_ID", "Actual_Qty"], "process": ["Batch_Log_ID", "Phase_ID", "Parameter_ID", "Actual_Value"],
         "detail": ["Batch_Log_ID", "UnitProcedure_ID", "Phase_ID", "Code"], "time": ["Batch_Log_ID", "metric", "value"]}
# the column names of the export files (what the upload pipeline reads)
EXPORT_COLUMNS = {
    "batch": ["Batch_Log_ID", "Campaign_ID", "Lot_ID", "Batch_ID", "Product_ID", "Product_Name", "Recipe_ID", "Recipe_Name",
              "Recipe_Version", "Recipe_State", "Recipe_Type", "Recipe_Approval_CD", "Train_ID", "Batch_Size", "Archive_CD",
              "Log_Open_DT", "Batch_Server_Name", "Formula_Name", "Log_Open_DT_UTC", "Batch_Auto_Start"],
    "detail": ["Code", "Description", "Batch_Log_ID", "DateTime", "UnitOrConnection", "UnitProcedure_ID", "Operation_ID",
               "Phase_ID", "Phase_Instance_ID", "DoneBy_User_ID", "Phase_Label", "CheckBy_User_ID", "Action_CD",
               "Batch_Server_Name", "DateTimeUTC", "AuthSession_ID"],
    "in": ["Batch_Log_ID", "DateTime", "UnitOrConnection", "UnitProcedure_ID", "Operation_ID", "Phase_ID", "Phase_Instance_ID",
           "Material_Parameter", "Phase_Label", "Material_ID", "Material_Instance_ID", "Material_Name", "UnitOfMeasure",
           "Mtrl_Campaign_ID", "Mtrl_Lot_ID", "Mtrl_Batch_ID", "Actual_Qty", "Target_Qty", "Batch_Server_Name", "DateTimeUTC",
           "HighDeviationValue", "LowDeviationValue", "UID"],
    "out": ["Batch_Log_ID", "DateTime", "UnitOrConnection", "UnitProcedure_ID", "Operation_ID", "Phase_ID", "Phase_Instance_ID",
            "Material_Parameter", "Phase_Label", "Material_ID", "Material_Name", "UnitOfMeasure", "Actual_Qty", "Target_Qty",
            "Batch_Server_Name", "DateTimeUTC"],
    "process": ["Batch_Log_ID", "DateTime", "UnitOrConnection", "UnitProcedure_ID", "Operation_ID", "Phase_ID", "Phase_Instance_ID",
                "Phase_Label", "Parameter_ID", "Actual_Value", "Target_Value", "UnitOfMeasure", "Batch_Server_Name", "DateTimeUTC",
                "HighDeviationValue", "LowDeviationValue", "HighLimitValue", "LowLimitValue"],
    "time": ["unit", "procedure", "startTime", "endTime", "metric", "ideal", "value", "diff", "score", "detailLink"],
}
# other spellings of a column that some databases use
ALIASES = {"Code": ["Action_CD", "ActionCode", "Action_Code"], "Description": ["Action_Desc", "Action_Description", "ActionDescription"],
           "DateTime": ["Date_Time", "Event_DT", "EventDateTime", "Timestamp"], "UnitOrConnection": ["Unit_ID", "Unit_Name"],
           "Log_Open_DT": ["Open_DT", "Start_DT", "Batch_Start"]}
DEFAULTS = {"kind": "mssql", "server": "", "port": "", "database": "", "auth": "windows", "user": "", "driver": "",
            "encrypt": False, "trust_cert": True, "odbc": "", "path": "data/live_demo.db", "schema": "dbo",
            "tables": dict(DEFAULT_TABLES), "poll_seconds": 60, "watch": 3, "lookback_hours": 0, "enabled": False, "timeout": 8}


class LiveError(Exception):
    """A problem a person can act on (wrong server name, missing table ...). The message is shown in the dashboard."""


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


_IDENT = re.compile(r"^[A-Za-z_#@$][A-Za-z0-9_ #@$\-]{0,127}$")


def quote(name: str, kind: str) -> str:
    """Quote a [schema.]table or a column name. Anything that is not a plain name is refused (no SQL can be slipped in)."""
    parts = [p.strip().strip('[]"`') for p in str(name).split(".")]
    if not parts or not all(p and _IDENT.match(p) and "--" not in p for p in parts):
        raise LiveError(f"'{name}' is not a valid table or column name")
    if kind == "sqlite":
        return ".".join('"' + p.replace('"', '""') + '"' for p in parts)
    return ".".join("[" + p.replace("]", "]]") + "]" for p in parts)


# ---------------------------------------------------------------------------------------------- settings
def clean_config(c: Optional[dict]) -> dict:
    c = c or {}
    out = json.loads(json.dumps(DEFAULTS))
    for k in DEFAULTS:
        if k in c and c[k] is not None:
            out[k] = c[k]
    out["kind"] = out["kind"] if out["kind"] in ("mssql", "odbc", "sqlite") else "mssql"
    out["auth"] = "sql" if out["auth"] == "sql" else "windows"
    for k in ("server", "port", "database", "user", "driver", "odbc", "path", "schema"):
        out[k] = str(out[k] or "").strip()
    if out["port"] and not out["port"].isdigit():
        raise LiveError("The port must be a number (leave it empty for the default)")
    tabs = c.get("tables") or {}
    out["tables"] = {r: str(tabs.get(r, DEFAULT_TABLES[r]) or "").strip() for r in ROLES}
    for r, t in out["tables"].items():
        if t:
            quote(t, out["kind"])
    if out["schema"]:
        quote(out["schema"], out["kind"])
    num = lambda v, d: float(v) if str(v).strip() not in ("", "None") else d   # noqa: E731
    out["poll_seconds"] = int(max(5 if out["kind"] == "sqlite" else 15, min(3600, num(out["poll_seconds"], 60))))
    out["watch"] = int(max(1, min(20, num(out["watch"], 3))))
    out["lookback_hours"] = max(0.0, min(24 * 365, num(out["lookback_hours"], 0)))
    out["timeout"] = int(max(2, min(60, num(out["timeout"], 8))))
    for k in ("encrypt", "trust_cert", "enabled"):
        out[k] = bool(out[k]) if not isinstance(out[k], str) else out[k].lower() in ("1", "true", "yes", "on")
    # a password typed into an ODBC connection string is taken out: it must not be saved to disk
    out["odbc"] = re.sub(r"(?i)(^|;)\s*(pwd|password)\s*=\s*(\{[^}]*\}|[^;]*)", r"\1", out["odbc"]).strip(";")
    return out


def odbc_password(odbc: str) -> Optional[str]:
    m = re.search(r"(?i)(?:^|;)\s*(?:pwd|password)\s*=\s*(\{[^}]*\}|[^;]*)", odbc or "")
    return m.group(1).strip("{}") if m else None


def load_config(path) -> dict:
    try:
        raw = json.loads(pathlib.Path(path).read_text("utf-8"))
    except Exception:   # noqa - no file yet, or a broken one: start from the defaults
        raw = {}
    try:
        return clean_config(raw)
    except LiveError:
        return clean_config({})


def save_config(path, cfg: dict) -> None:
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean_config(cfg), indent=2), "utf-8")
    tmp.replace(p)


def configured(cfg: dict) -> bool:
    return bool({"mssql": cfg.get("server") and cfg.get("database"), "odbc": cfg.get("odbc"), "sqlite": cfg.get("path")}[cfg["kind"]])


def describe(cfg: dict) -> str:
    return {"mssql": f"{cfg.get('server')} / {cfg.get('database')}", "odbc": "ODBC connection",
            "sqlite": f"demo database {pathlib.PurePath(cfg.get('path') or '').name}"}[cfg["kind"]]


# ---------------------------------------------------------------------------------------------- connection
def drivers() -> list:
    try:
        import pyodbc
        return list(pyodbc.drivers())
    except Exception:   # noqa
        return []


def best_driver() -> Optional[str]:
    ds = drivers()
    for d in ("ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server", "SQL Server Native Client 11.0", "SQL Server"):
        if d in ds:
            return d
    return next((d for d in ds if "SQL Server" in d), None)


def _odbc_value(v) -> str:
    v = str(v)
    return "{" + v.replace("}", "}}") + "}" if re.search(r"[;{}=\s]", v) else v


def friendly(ex) -> str:
    """Turn a driver error into one sentence a person can act on."""
    m = re.sub(r"\s+", " ", str(ex)).strip()
    low = m.lower()
    if "login failed" in low:
        return "The database refused the sign-in: wrong user or password, or this account has no access."
    if "cannot open database" in low:
        return "The database name is wrong, or this account may not open that database."
    if any(k in low for k in ("tcp provider", "named pipes", "server does not exist", "network-related", "login timeout", "timeout expired", "could not open a connection")):
        return "The server could not be reached. Check the server name (and instance), the network / VPN and the firewall."
    if "data source name not found" in low or "can't open lib" in low or "specified driver could not be loaded" in low:
        return "The ODBC driver named in the settings is not installed on this computer."
    if "ssl" in low or "certificate" in low:
        return "The encrypted connection failed. Tick 'Trust the server certificate', or ask IT for the server certificate."
    if "invalid object name" in low or "no such table" in low:
        return "A table was not found in the database: " + m[:180]
    if "invalid column name" in low or "no such column" in low:
        return "A column was not found in the database: " + m[:180]
    if "unable to open database file" in low:
        return "The database file could not be opened."
    return m[:260]


def connect(cfg: dict, password: Optional[str] = None, root: Optional[pathlib.Path] = None):
    kind = cfg["kind"]
    if kind == "sqlite":
        p = pathlib.Path(cfg["path"] or "")
        if not p.is_absolute() and root is not None:
            p = root / p
        if not p.exists():
            raise LiveError(f"The demo database {p.name} does not exist yet. Press 'Create the demo database' first.")
        try:
            return sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=15, check_same_thread=False)
        except Exception as ex:   # noqa
            raise LiveError(friendly(ex))
    try:
        import pyodbc
    except ImportError:
        raise LiveError("The Python package 'pyodbc' is missing. Install it with:  .venv\\Scripts\\pip install pyodbc")
    if kind == "odbc":
        if not cfg["odbc"]:
            raise LiveError("Enter the ODBC connection string.")
        cs = cfg["odbc"] + (f";PWD={_odbc_value(password)}" if password else "")
    else:
        if not cfg["server"] or not cfg["database"]:
            raise LiveError("Enter the server name and the database name.")
        drv = cfg["driver"] or best_driver()
        if not drv:
            raise LiveError("No ODBC driver for SQL Server is installed on this computer (install 'ODBC Driver 18 for SQL Server').")
        server = cfg["server"] + (f",{cfg['port']}" if cfg["port"] else "")
        parts = [f"DRIVER={{{drv}}}", f"SERVER={_odbc_value(server)}", f"DATABASE={_odbc_value(cfg['database'])}",
                 "APP=Colgate Anomaly Detection (read-only)", "ApplicationIntent=ReadOnly"]
        if re.search(r"ODBC Driver 1[78]", drv):
            parts += [f"Encrypt={'yes' if cfg['encrypt'] else 'no'}", f"TrustServerCertificate={'yes' if cfg['trust_cert'] else 'no'}"]
        if cfg["auth"] == "windows":
            parts.append("Trusted_Connection=yes")
        else:
            if not cfg["user"]:
                raise LiveError("Enter the SQL login (user name).")
            if not password:
                raise LiveError("Enter the password of the SQL login. It is not saved: enter it again after a server restart, "
                                "or set the environment variable CDC_LIVE_PASSWORD.")
            parts += [f"UID={_odbc_value(cfg['user'])}", f"PWD={_odbc_value(password)}"]
        cs = ";".join(parts)
    try:
        con = pyodbc.connect(cs, timeout=cfg["timeout"], readonly=True, autocommit=True)
        try:
            con.timeout = 90        # seconds per query
        except Exception:   # noqa
            pass
        return con
    except Exception as ex:   # noqa
        raise LiveError(friendly(ex))


class Source:
    """One open connection plus the table and column names found in the database."""

    def __init__(self, cfg: dict, password: Optional[str] = None, root: Optional[pathlib.Path] = None):
        self.cfg, self.kind = cfg, cfg["kind"]
        self.con = connect(cfg, password, root)
        self._cols: dict = {}

    def close(self):
        try:
            self.con.close()
        except Exception:   # noqa
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # ---- names
    def has(self, role: str) -> bool:
        return bool(self.cfg["tables"].get(role))

    def table(self, role: str) -> str:
        t = self.cfg["tables"].get(role)
        if not t:
            raise LiveError(f"No table is set for the {LABEL[role].lower()}.")
        if self.kind == "mssql" and "." not in t and self.cfg.get("schema"):
            t = f"{self.cfg['schema']}.{t}"
        return quote(t, self.kind)

    def _q(self, sql: str, params=()):
        cur = self.con.cursor()
        try:
            cur.execute(sql, tuple(params))
            cols = [d[0] for d in cur.description] if cur.description else []
            return cols, [tuple(r) for r in cur.fetchall()]
        except LiveError:
            raise
        except Exception as ex:   # noqa
            raise LiveError(friendly(ex))
        finally:
            try:
                cur.close()
            except Exception:   # noqa
                pass

    def columns(self, role: str) -> list:
        if role not in self._cols:
            cols, _ = self._q(f"SELECT * FROM {self.table(role)} WHERE 1=0")
            self._cols[role] = cols
        return self._cols[role]

    def col(self, role: str, name: str, required: bool = True) -> Optional[str]:
        cols = self.columns(role)
        for w in [name] + ALIASES.get(name, []):
            for c in cols:
                if _norm(c) == _norm(w):
                    return c
        if required:
            raise LiveError(f"The {LABEL[role].lower()} table ({self.cfg['tables'][role]}) has no column '{name}'.")
        return None

    def qc(self, role: str, name: str, required: bool = True) -> Optional[str]:
        c = self.col(role, name, required)
        return quote(c, self.kind) if c else None

    def _top(self, n: int, select: str, rest: str) -> str:
        n = int(n)
        if self.kind == "sqlite" or (self.kind == "odbc" and "sqlserver" not in _norm(self.cfg.get("odbc"))):
            return f"SELECT {select} {rest} LIMIT {n}"
        return f"SELECT TOP {n} {select} {rest}"

    # ---- reading
    def recent(self, n: int) -> list:
        """The newest batches in the header table (newest first)."""
        T = self.table("batch")
        log, bid = self.qc("batch", "Batch_Log_ID"), self.qc("batch", "Batch_ID")
        extra = [(k, self.qc("batch", c, False)) for k, c in (("opened", "Log_Open_DT"), ("train", "Train_ID"), ("lot", "Lot_ID"), ("product", "Product_Name"))]
        extra = [(k, c) for k, c in extra if c]
        opened = dict(extra).get("opened")
        where, params = "", []
        if self.cfg.get("lookback_hours") and opened:
            since = dt.datetime.now() - dt.timedelta(hours=float(self.cfg["lookback_hours"]))
            where, params = f"WHERE {opened} >= ?", [since.strftime("%Y-%m-%d %H:%M:%S") if self.kind == "sqlite" else since]
        order = f"ORDER BY {opened} DESC" if opened else ""
        cols, rows = self._q(self._top(n, ", ".join([log, bid] + [c for _, c in extra]), f"FROM {T} {where} {order}"), params)
        names = ["log_id", "batch_id"] + [k for k, _ in extra]
        out = []
        for r in rows:
            d = {k: (v.strip() if isinstance(v, str) else v) for k, v in zip(names, r)}
            if isinstance(d.get("opened"), (dt.datetime, dt.date)):
                d["opened"] = d["opened"].strftime("%Y-%m-%d %H:%M:%S")
            d["log_id"] = str(d["log_id"]); d["batch_id"] = str(d["batch_id"])
            out.append(d)
        return out

    def fingerprint(self, log_id) -> str:
        """Row counts and the latest time stamp of the tables that grow while a batch runs."""
        parts = []
        for role in ("detail", "in", "process", "out"):
            if not self.has(role):
                continue
            try:
                lc = self.qc(role, "Batch_Log_ID")
            except LiveError:
                if role in OPTIONAL_ROLES:
                    continue
                raise
            tcol = self.qc(role, "DateTime", False) or self.qc(role, "DateTimeUTC", False)
            _, r = self._q(f"SELECT COUNT(*){', MAX(' + tcol + ')' if tcol else ''} FROM {self.table(role)} WHERE {lc} = ?", [log_id])
            n, last = (r[0][0], r[0][1] if tcol else "") if r else (0, "")
            parts.append(f"{role}:{n}:{last}")
        return "|".join(parts)

    def frames(self, batch_id: Optional[str] = None, log_id=None) -> tuple[dict, str]:
        """All tables of one batch as DataFrames, keyed by role. Returns (frames, batch_log_id)."""
        T = self.table("batch")
        log, bid = self.qc("batch", "Batch_Log_ID"), self.qc("batch", "Batch_ID")
        opened = self.qc("batch", "Log_Open_DT", False)
        order = f" ORDER BY {opened} DESC" if opened else ""
        if log_id is not None:
            cols, rows = self._q(f"SELECT * FROM {T} WHERE {log} = ?{order}", [log_id])
        else:
            want = str(batch_id or "").strip()
            if not want:
                raise LiveError("Enter a batch number.")
            cols, rows = [], []
            tries = [want] + ([want.lstrip("0") or "0", want.zfill(5)] if want.isdigit() else [])
            for w in dict.fromkeys(tries):
                cols, rows = self._q(f"SELECT * FROM {T} WHERE {bid} = ?{order}", [w])
                if rows:
                    break
        if not rows:
            raise LiveError(f"Batch {batch_id or log_id} was not found in the batch header table ({self.cfg['tables']['batch']}).")
        head = pd.DataFrame.from_records([rows[0]], columns=cols)
        lid = rows[0][cols.index(self.col("batch", "Batch_Log_ID"))]
        out = {"batch": head}
        for role in ("in", "out", "process", "detail", "time"):
            if not self.has(role):
                continue
            try:
                lc = self.qc(role, "Batch_Log_ID")
                tcol = self.qc(role, "DateTime", False) or self.qc(role, "DateTimeUTC", False) or self.qc(role, "startTime", False)
            except LiveError:
                if role in OPTIONAL_ROLES:
                    continue
                raise
            c2, r2 = self._q(f"SELECT * FROM {self.table(role)} WHERE {lc} = ?" + (f" ORDER BY {tcol}" if tcol else ""), [lid])
            out[role] = pd.DataFrame.from_records(r2, columns=c2)
        return out, str(lid).strip() if isinstance(lid, str) else str(lid)

    def check(self) -> dict:
        """Look at every table: found? the needed columns there? (used by 'Test connection')."""
        out = {}
        for role in ROLES:
            name = self.cfg["tables"].get(role)
            if not name:
                out[role] = {"role": role, "label": LABEL[role], "table": "", "ok": role not in REQUIRED_ROLES, "skipped": True,
                             "message": "not used" if role not in REQUIRED_ROLES else "no table set"}
                continue
            try:
                cols = self.columns(role)
                missing = [c for c in NEEDS[role] if not self.col(role, c, False)]
                out[role] = {"role": role, "label": LABEL[role], "table": name, "ok": not missing, "n_columns": len(cols), "missing": missing,
                             "message": f"{len(cols)} columns" if not missing else "missing column" + ("s " if len(missing) > 1 else " ") + ", ".join(missing)}
            except LiveError as ex:
                out[role] = {"role": role, "label": LABEL[role], "table": name, "ok": False, "message": str(ex)}
        return out


def to_export(role: str, df: pd.DataFrame) -> pd.DataFrame:
    """Rename the database columns to the export spelling, fill the alternative names, write times as plain text."""
    df = df.copy()
    want = {_norm(c): c for c in EXPORT_COLUMNS.get(role, [])}
    ren = {c: want[_norm(c)] for c in df.columns if _norm(c) in want and want[_norm(c)] != c and want[_norm(c)] not in df.columns}
    df = df.rename(columns=ren)
    for name, alts in ALIASES.items():
        if name in want.values() and name not in df.columns:
            hit = next((c for c in df.columns for a in alts if _norm(c) == _norm(a)), None)
            if hit is not None:
                df[name] = df[hit]
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            df[c] = df[c].dt.strftime("%Y-%m-%d %H:%M:%S")
        elif df[c].dtype == object:
            df[c] = df[c].map(lambda v: v.strip() if isinstance(v, str)
                              else (v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, (dt.datetime, dt.date)) else v))
    return df


def export_files(frames: dict) -> list:
    """[(file name, CSV bytes)] in the export format, ready for ingest.bundle_files."""
    return [(f"{EXPORT_FILE[role]}-data.csv", to_export(role, df).to_csv(index=False).encode("utf-8")) for role, df in frames.items()]


def upload_id_for(cfg: dict, log_id) -> str:
    """One stable history entry per live batch: it is updated in place every time the batch is checked again."""
    key = f"{cfg['kind']}|{cfg.get('server')}|{cfg.get('database')}|{cfg.get('path') if cfg['kind'] == 'sqlite' else ''}|{log_id}"
    return "lv" + hashlib.sha1(key.encode()).hexdigest()[:10]


# ---------------------------------------------------------------------------------------------- watching
class LiveRunner:
    """Checks the newest batches every poll_seconds and re-analyses a batch when its tables changed.

    analyze(data, name, upload_id, label) -> result dict   (runs the normal pipeline and stores the result)"""

    def __init__(self, cfg_path, analyze: Callable[[bytes, str, str, str], dict], root: Optional[pathlib.Path] = None):
        self.cfg_path = pathlib.Path(cfg_path)
        self.root = root
        self.cfg = load_config(self.cfg_path)
        self.password: Optional[str] = os.environ.get("CDC_LIVE_PASSWORD") or None
        self.analyze = analyze
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self.busy = False
        self.state = {"last_poll": None, "last_ok": None, "last_error": None, "polls": 0, "checks": 0, "recent": [], "watching": {}}
        self.demo: Optional["DemoPlayer"] = None

    # ---- settings
    def set_config(self, raw: dict, password: Optional[str] = None, keep_password: bool = True) -> dict:
        pw = odbc_password((raw or {}).get("odbc", ""))
        cfg = clean_config({**self.cfg, **(raw or {})})
        with self.lock:
            if cfg_key(cfg) != cfg_key(self.cfg):
                self.state["watching"] = {}; self.state["recent"] = []
            self.cfg = cfg
            if password or pw:
                self.password = password or pw
            elif not keep_password:
                self.password = None
            save_config(self.cfg_path, cfg)
        self.wake.set()
        return cfg

    def set_enabled(self, on: bool):
        self.set_config({"enabled": bool(on)})
        if on:
            self.poll_soon()

    def poll_soon(self):
        """Check the database at the next tick of the loop instead of waiting for the interval."""
        with self.lock:
            self.state["_t"] = 0
        self.wake.set()

    # ---- one connection
    def source(self, cfg: Optional[dict] = None, password: Optional[str] = None) -> Source:
        cfg = cfg or self.cfg
        return Source(cfg, password if password is not None else self.password, self.root)

    def test(self, raw: Optional[dict] = None, password: Optional[str] = None) -> dict:
        cfg = clean_config({**self.cfg, **(raw or {})}) if raw else self.cfg
        pw = password or odbc_password((raw or {}).get("odbc", "")) or self.password
        t0 = time.time()
        try:
            with Source(cfg, pw, self.root) as s:
                tables = s.check()
                ok = all(tables[r]["ok"] for r in REQUIRED_ROLES)
                recent = []
                if tables["batch"]["ok"]:
                    try:
                        recent = s.recent(5)
                    except LiveError as ex:
                        tables["batch"].update(ok=False, message=str(ex)); ok = False
                msg = (f"Connected to {describe(cfg)}. " + ("All needed tables were found." if ok else "Some needed tables or columns are missing - see the list."))
                return {"ok": ok, "connected": True, "message": msg, "tables": tables, "recent": recent, "ms": int((time.time() - t0) * 1000)}
        except LiveError as ex:
            return {"ok": False, "connected": False, "message": str(ex), "tables": {}, "recent": [], "ms": int((time.time() - t0) * 1000)}

    def fetch(self, batch_id: Optional[str] = None, log_id=None) -> tuple[bytes, str, str, str]:
        """Read one batch now. Returns (zip bytes, file name, history id, label)."""
        with self.source() as s:
            frames, lid = s.frames(batch_id, log_id)
        head = frames["batch"]
        bid = str(head[self._name(head, "Batch_ID")].iloc[0]).strip() if self._name(head, "Batch_ID") else str(batch_id or lid)
        data, _ = bundle_files(export_files(frames), bid)
        return data, f"live_{bid}.zip", upload_id_for(self.cfg, lid), f"live database · {describe(self.cfg)}"

    @staticmethod
    def _name(df, col):
        return next((c for c in df.columns if _norm(c) == _norm(col)), None)

    # ---- the loop
    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._loop, name="live-db", daemon=True)
        self.thread.start()

    def _loop(self):
        while True:
            try:
                with self.lock:
                    on, every, last = self.cfg["enabled"], self.cfg["poll_seconds"], self.state.get("_t") or 0
                if on and time.time() - last >= every:
                    self.poll_once()
            except Exception:   # noqa - the watcher must never die
                traceback.print_exc()
            self.wake.wait(timeout=1.0)
            self.wake.clear()

    def poll_once(self) -> dict:
        with self.lock:
            cfg, pw = self.cfg, self.password
            self.state["_t"] = time.time()
            self.state["last_poll"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self.state["polls"] += 1
        try:
            self.busy = True
            with Source(cfg, pw, self.root) as s:
                recent = s.recent(cfg["watch"])
                with self.lock:
                    self.state["recent"] = recent
                for r in recent:
                    lid = r["log_id"]
                    fp = s.fingerprint(lid)
                    with self.lock:
                        w = self.state["watching"].get(lid)
                    if w and w.get("fingerprint") == fp:
                        continue
                    frames, lid2 = s.frames(log_id=lid)
                    data, _ = bundle_files(export_files(frames), r["batch_id"])
                    uid = upload_id_for(cfg, lid)
                    res = self.analyze(data, f"live_{r['batch_id']}.zip", uid, f"live database · {describe(cfg)}")
                    b = next(iter((res or {}).get("batches", {}).values()), {}) if res else {}
                    tt = (b.get("tt") or {}).get("summary") or {}
                    shown = next(iter((res or {}).get("batches", {})), r["batch_id"]) if res else r["batch_id"]
                    with self.lock:
                        self.state["checks"] += 1
                        self.state["watching"][lid] = {
                            **r, "batch_id": str(shown), "db_batch_id": r["batch_id"], "fingerprint": fp, "upload_id": res.get("upload_id") if res else None, "uploaded_at": res.get("uploaded_at") if res else None,
                            "version": (w or {}).get("version", 0) + 1, "changed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "ok": bool(res and res.get("ok") and b.get("ok", True)), "error": None if (res and res.get("ok")) else (res or {}).get("error"),
                            "step": b.get("current_phase"), "complete": bool((b.get("status") or {}).get("complete")),
                            "pred_ph": ((b.get("prediction") or {}).get("ph") or {}).get("value"),
                            "pred_sg": ((b.get("prediction") or {}).get("sg") or {}).get("value"),
                            "n_quality": (tt.get("quality") or {}).get("n_anomaly"), "n_time": (tt.get("time") or {}).get("n_anomaly")}
                keep = {r["log_id"] for r in recent}
                with self.lock:
                    self.state["watching"] = {k: v for k, v in self.state["watching"].items() if k in keep}
                    self.state["last_ok"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    self.state["last_error"] = None
        except LiveError as ex:
            with self.lock:
                self.state["last_error"] = str(ex)
        except Exception as ex:   # noqa
            traceback.print_exc()
            with self.lock:
                self.state["last_error"] = f"{type(ex).__name__}: {ex}"
        finally:
            self.busy = False
        return self.status()

    def status(self) -> dict:
        with self.lock:
            cfg = dict(self.cfg); st = {k: v for k, v in self.state.items() if not k.startswith("_")}
            nxt = max(0, int(cfg["poll_seconds"] - (time.time() - (self.state.get("_t") or 0)))) if cfg["enabled"] else None
            watching = sorted(st["watching"].values(), key=lambda w: str(w.get("opened") or ""), reverse=True)
        demo_path = self._demo_path()
        return {"available": True, "pyodbc": bool(drivers()) or _has_pyodbc(), "drivers": drivers(), "best_driver": best_driver(),
                "config": cfg, "configured": configured(cfg), "describe": describe(cfg) if configured(cfg) else "",
                "has_password": bool(self.password), "enabled": cfg["enabled"], "busy": self.busy,
                "connected": bool(st["last_ok"]) and not st["last_error"], "last_poll": st["last_poll"], "last_ok": st["last_ok"],
                "last_error": st["last_error"], "polls": st["polls"], "checks": st["checks"], "next_poll_in": nxt,
                "recent": st["recent"], "watching": watching,
                "demo": {"exists": demo_path.exists(), "path": str(demo_path.relative_to(self.root)) if self.root and demo_path.is_relative_to(self.root) else str(demo_path),
                         "playing": self.demo.info() if self.demo and self.demo.alive() else None}}

    def _demo_path(self) -> pathlib.Path:
        p = pathlib.Path(DEFAULTS["path"])
        return (self.root / p) if self.root else p


def cfg_key(cfg: dict) -> str:
    return f"{cfg['kind']}|{cfg.get('server')}|{cfg.get('database')}|{cfg.get('odbc')}|{cfg.get('path')}|{json.dumps(cfg.get('tables'), sort_keys=True)}"


def _has_pyodbc() -> bool:
    try:
        import pyodbc  # noqa: F401
        return True
    except Exception:   # noqa
        return False


# ---------------------------------------------------------------------------------------------- demo database
DATE_COLS = ("DateTime", "DateTimeUTC", "Log_Open_DT", "Log_Open_DT_UTC")


def _iso(series: pd.Series) -> pd.Series:
    s = series.astype(str).str.strip()
    s = s.str.replace(r"(\d+)(st|nd|rd|th)", r"\1", regex=True).str.replace(r"\s+at\s+", " ", regex=True)
    t = pd.to_datetime(s, errors="coerce", format="mixed", utc=False)
    try:
        t = t.dt.tz_localize(None)
    except (TypeError, AttributeError):
        pass
    return t.dt.strftime("%Y-%m-%d %H:%M:%S").where(t.notna(), None)


def _db_frame(df: pd.DataFrame) -> pd.DataFrame:
    """An export table as it would sit in the database: plant-system extras dropped, times as datetime text."""
    df = df[[c for c in df.columns if not _norm(c).startswith("twinthread")]].copy()
    for c in DATE_COLS:
        if c in df.columns:
            df[c] = _iso(df[c])
    df = df.astype(object).where(df.notna(), None)
    return df.map(lambda v: (v.strip() or None) if isinstance(v, str) else v)


def _write(con: sqlite3.Connection, table: str, df: pd.DataFrame):
    if df is None or df.empty:
        return
    cols = list(df.columns)
    have = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]
    if not have:
        con.execute(f'CREATE TABLE "{table}" (' + ", ".join(f'"{c}" TEXT' for c in cols) + ")")
        if "Batch_Log_ID" in cols:
            con.execute(f'CREATE INDEX "ix_{table}_log" ON "{table}" ("Batch_Log_ID")')
        if "Batch_ID" in cols:
            con.execute(f'CREATE INDEX "ix_{table}_bid" ON "{table}" ("Batch_ID")')
        have = cols
    for c in cols:
        if c not in have:
            con.execute(f'ALTER TABLE "{table}" ADD COLUMN "{c}" TEXT'); have.append(c)
    q = f'INSERT INTO "{table}" (' + ", ".join(f'"{c}"' for c in cols) + ") VALUES (" + ",".join("?" * len(cols)) + ")"
    con.executemany(q, [tuple(r) for r in df.itertuples(index=False, name=None)])


def tables_from_zip(raw: bytes) -> dict:
    """{role: DataFrame} of the export tables in one batch ZIP (only the five MES tables)."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for m in z.infolist():
            if m.is_dir():
                continue
            r = export_role(m.filename, z.read(m))
            if r in ("batch", "in", "out", "process", "detail") and r not in out:
                try:
                    out[r] = read_table(z.read(m), m.filename)
                except Exception:   # noqa
                    pass
    return out


def build_demo(hist, path, n: int = 6, folders: Optional[list] = None) -> dict:
    """Create the demo database from real batches: the stored uploads in the history (or batch folders on disk).
    Only batches with the batch header, material charges, process parameters and event log are used."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    picked, seen = [], set()
    sources = []
    for f in folders or []:
        f = pathlib.Path(f)
        files = [(p.name, p.read_bytes()) for p in f.glob("*.csv")]
        if files:
            sources.append(("folder", f.name, bundle_files(files)[0]))
    if hist is not None and not sources:
        for u in hist.list_uploads(400):
            if u.get("source") in ("reference", "live", "sample") or not str(u.get("filename", "")).lower().endswith(".zip"):
                continue
            sources.append(("history", u["id"], None))
    con = sqlite3.connect(tmp)
    try:
        for kind, ref, raw in sources:
            if len(picked) >= n:
                break
            if raw is None:
                _, raw = hist.get_file(ref)
            if not raw:
                continue
            try:
                tabs = tables_from_zip(raw)
            except Exception:   # noqa
                continue
            if not all(r in tabs and not tabs[r].empty for r in ("batch", "in", "process", "detail")):
                continue
            head = tabs["batch"]
            if "Batch_ID" not in head or "Batch_Log_ID" not in head:
                continue
            bid = str(head["Batch_ID"].iloc[0]).strip()
            if bid in seen:
                continue
            seen.add(bid)
            for role, df in tabs.items():
                _write(con, DEFAULT_TABLES[role], _db_frame(df.head(1) if role == "batch" else df))
            picked.append(bid)
        con.commit()
    finally:
        con.close()
    if not picked:
        tmp.unlink(missing_ok=True)
        raise LiveError("No stored batch had all the tables the demo needs (batch header, material charges, process parameters, event log).")
    tmp.replace(path)
    c2 = sqlite3.connect(path)
    c2.execute("PRAGMA journal_mode=WAL"); c2.close()
    return {"ok": True, "batches": picked, "path": str(path)}


class DemoPlayer:
    """Plays one batch of the demo database as if it were running right now: its records are copied under a new batch
    number (D + number) with the time stamps moved to today, a few at a time, in time order, over `minutes` minutes."""

    def __init__(self, path, log_id: Optional[str] = None, minutes: float = 4.0):
        self.path, self.src_log, self.minutes = pathlib.Path(path), log_id, max(0.5, min(60.0, float(minutes)))
        self.stop_flag = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self.done_rows = 0; self.total_rows = 0; self.batch_id = None; self.log_id = None; self.started = None; self.error = None; self.finished = False

    def alive(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def info(self) -> dict:
        return {"batch_id": self.batch_id, "log_id": self.log_id, "rows": self.done_rows, "total": self.total_rows,
                "pct": round(100.0 * self.done_rows / self.total_rows, 1) if self.total_rows else 0.0, "minutes": self.minutes,
                "started": self.started, "error": self.error, "finished": self.finished}

    def start(self):
        self.thread = threading.Thread(target=self._run, name="live-demo", daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.stop_flag.set()

    def _run(self):
        try:
            con = sqlite3.connect(self.path, timeout=30)
            con.execute("PRAGMA journal_mode=WAL")
            src = self.src_log
            if not src:   # the newest real batch (not an earlier demo copy)
                row = con.execute('SELECT "Batch_Log_ID" FROM "BatchIdLog" WHERE "Batch_ID" NOT LIKE \'D%\' ORDER BY "Log_Open_DT" DESC LIMIT 1').fetchone()
                if not row:
                    raise LiveError("The demo database has no batch to play.")
                src = row[0]
            head = pd.read_sql('SELECT * FROM "BatchIdLog" WHERE "Batch_Log_ID" = ?', con, params=[src])
            if head.empty:
                raise LiveError(f"Batch log {src} is not in the demo database.")
            kids = {}
            for role in ("in", "out", "process", "detail"):
                t = DEFAULT_TABLES[role]
                if con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", [t]).fetchone():
                    kids[t] = pd.read_sql(f'SELECT * FROM "{t}" WHERE "Batch_Log_ID" = ?', con, params=[src])
            stamp = time.strftime("%H%M%S")
            new_log = f"DEMO{stamp}"
            self.batch_id = f"D{str(head['Batch_ID'].iloc[0]).strip()}"
            self.log_id = new_log
            # one demo batch at a time: earlier demo copies (their log ids start with DEMO) are removed first
            for t in ["BatchIdLog"] + list(kids):
                con.execute(f'DELETE FROM "{t}" WHERE "Batch_Log_ID" LIKE \'DEMO%\'')
            con.commit()
            times = []
            for df in kids.values():
                if "DateTime" in df:
                    times.append(pd.to_datetime(df["DateTime"], errors="coerce"))
            allt = pd.concat(times) if times else pd.Series(dtype="datetime64[ns]")
            t0 = allt.min(); t1 = allt.max()
            if pd.isna(t0):
                raise LiveError("The batch has no time stamps to play.")
            shift = pd.Timestamp.now().floor("s") - t0
            span = max((t1 - t0).total_seconds(), 1.0)

            def moved(df):
                df = df.copy()
                df["Batch_Log_ID"] = new_log
                for c in ("DateTime", "DateTimeUTC", "Log_Open_DT", "Log_Open_DT_UTC"):
                    if c in df:
                        t = pd.to_datetime(df[c], errors="coerce") + shift
                        df[c] = t.dt.strftime("%Y-%m-%d %H:%M:%S").where(t.notna(), None)
                return df.astype(object).where(df.notna(), None)

            h = moved(head)
            h["Batch_ID"] = self.batch_id
            if "Lot_ID" in h:
                h["Lot_ID"] = "DEMO-" + str(h["Lot_ID"].iloc[0] or "")
            _write(con, "BatchIdLog", h); con.commit()
            queue, rows = [], {}            # queue: (seconds after the batch start, table, row number) in time order
            for t, df in kids.items():
                if df.empty:
                    continue
                tt = pd.to_datetime(df["DateTime"], errors="coerce") if "DateTime" in df else pd.Series([t0] * len(df))
                secs = (tt.fillna(t0) - t0).dt.total_seconds().tolist()
                rows[t] = moved(df)
                queue += [(s, t, i) for i, s in enumerate(secs)]
            queue.sort(key=lambda q: q[0])
            self.total_rows = len(queue); self.started = time.strftime("%Y-%m-%d %H:%M:%S")
            w0 = time.time(); i = 0
            while i < len(queue) and not self.stop_flag.is_set():
                cut = (time.time() - w0) / (self.minutes * 60.0) * span
                due = {}
                while i < len(queue) and queue[i][0] <= cut:
                    due.setdefault(queue[i][1], []).append(queue[i][2]); i += 1
                for t, idx in due.items():
                    _write(con, t, rows[t].iloc[idx])
                if due:
                    con.commit()
                self.done_rows = i
                self.stop_flag.wait(1.0)
            self.finished = i >= len(queue)
            con.close()
        except Exception as ex:   # noqa
            traceback.print_exc()
            self.error = str(ex)

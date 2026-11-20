"""
Upload / result history (SQLite, data/history.db).

Every analysed upload is stored with its full result JSON (gzip) and the original file bytes (gzip, so that the
batch can be re-evaluated when the actual pH / SG is entered later).  One row per batch summarises what the
dashboard's History page shows: time of upload, phase reached, predictions with intervals, actuals, anomaly
counts, reliability, and whether the batch may be used for plant calibration (real batches only - the bundled
synthetic samples are excluded automatically).
"""
from __future__ import annotations
import gzip, json, pathlib, sqlite3, time, uuid
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY, uploaded_at TEXT NOT NULL, filename TEXT, size_bytes INTEGER, n_batches INTEGER,
    elapsed_s REAL, source TEXT, data_label TEXT, result_gz BLOB, file_gz BLOB
);
CREATE TABLE IF NOT EXISTS batches (
    upload_id TEXT NOT NULL, batch_id TEXT NOT NULL, analysed_at TEXT NOT NULL,
    current_phase INTEGER, progress REAL, complete INTEGER,
    pred_ph REAL, ph_lo REAL, ph_hi REAL, pred_sg REAL, sg_lo REAL, sg_hi REAL,
    raw_pred_ph REAL, raw_pred_sg REAL,
    actual_ph REAL, actual_sg REAL, actual_source TEXT,
    n_critical INTEGER, n_warning INTEGER, n_info INTEGER, status TEXT, reliability TEXT,
    use_for_calibration INTEGER DEFAULT 1, is_reference INTEGER DEFAULT 0, note TEXT,
    PRIMARY KEY (upload_id, batch_id)
);
CREATE INDEX IF NOT EXISTS idx_batches_time ON batches (analysed_at);
"""
MIGRATIONS = [("batches", "batch_start", "TEXT")]     # columns added after the first release (ALTER TABLE if missing)


class History:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
            for table, col, typ in MIGRATIONS:
                cols = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
                if col not in cols:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ------------------------------------------------------------------------------------------
    def record(self, result: dict, filename: str, file_bytes: Optional[bytes], source: str = "upload",
               data_label: str = "", use_for_calibration: Optional[bool] = None, note: str = "") -> str:
        uid = result.get("upload_id") or uuid.uuid4().hex[:12]
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        result["upload_id"] = uid
        result["uploaded_at"] = now
        use_cal = (source in ("upload", "reference")) if use_for_calibration is None else bool(use_for_calibration)
        # the original file is kept so that a batch can be re-evaluated later; an upload that gave no batch has nothing to
        # re-evaluate and is not listed on the History page, so its file (up to hundreds of MB) is not stored
        keep_file = bool(file_bytes) and bool(result.get("batches"))
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO uploads VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (uid, now, filename, len(file_bytes) if file_bytes else None, len(result.get("batches", {})),
                       result.get("elapsed_s"), source, data_label, gzip.compress(json.dumps(result, default=str).encode()),
                       gzip.compress(file_bytes) if keep_file else None))
            for bid, b in result.get("batches", {}).items():
                c.execute("INSERT OR REPLACE INTO batches (upload_id, batch_id, analysed_at, current_phase, progress, complete, "
                          "pred_ph, ph_lo, ph_hi, pred_sg, sg_lo, sg_hi, raw_pred_ph, raw_pred_sg, actual_ph, actual_sg, actual_source, "
                          "n_critical, n_warning, n_info, status, reliability, use_for_calibration, is_reference, note, batch_start) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (uid, bid, now, *self._summary(b), 1 if use_cal else 0, 1 if source == "reference" else 0, note,
                           b.get("batch_start")))
        return uid

    @staticmethod
    def _summary(b: dict):
        if not b.get("ok"):
            return (None, None, 0, None, None, None, None, None, None, None, None, None, None, None, 0, 0, 0, "error", "unreliable")
        p = b["prediction"]; s = b.get("anomaly_summary", {}).get("by_severity", {})
        ph, sg = p.get("ph", {}), p.get("sg", {})
        act = b.get("actual", {})
        return (b.get("current_phase"), b.get("progress_pct"), 1 if b["status"].get("complete") else 0,
                ph.get("value"), ph.get("lo"), ph.get("hi"), sg.get("value"), sg.get("lo"), sg.get("hi"),
                (ph.get("raw") or {}).get("value", ph.get("value")), (sg.get("raw") or {}).get("value", sg.get("value")),
                act.get("ph"), act.get("sg"), act.get("source"),
                s.get("critical", 0), s.get("warning", 0), s.get("info", 0),
                b.get("anomaly_summary", {}).get("status"), b.get("reliability", {}).get("level"))

    # ------------------------------------------------------------------------------------------
    def list_uploads(self, limit: int = 2500) -> list:
        with self._conn() as c:
            ups = c.execute("SELECT id, uploaded_at, filename, size_bytes, n_batches, elapsed_s, source, data_label FROM uploads "
                            "ORDER BY uploaded_at DESC LIMIT ?", (limit,)).fetchall()
            out = []
            for u in ups:
                bs = c.execute("SELECT * FROM batches WHERE upload_id=? ORDER BY batch_id", (u["id"],)).fetchall()
                out.append({**dict(u), "batches": [dict(b) for b in bs]})
        return out

    def list_batches(self, limit: int = 5000) -> list:
        with self._conn() as c:
            rows = c.execute("SELECT b.*, u.filename, u.source, u.data_label, u.uploaded_at FROM batches b JOIN uploads u ON u.id=b.upload_id "
                             "ORDER BY b.analysed_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get_result(self, upload_id: str) -> Optional[dict]:
        with self._conn() as c:
            r = c.execute("SELECT result_gz FROM uploads WHERE id=?", (upload_id,)).fetchone()
        return json.loads(gzip.decompress(r["result_gz"])) if r and r["result_gz"] else None

    def patch_result(self, upload_id: str, result: dict):
        """Replace the stored result JSON of an upload without touching its time stamp, file or summary rows."""
        with self._conn() as c:
            c.execute("UPDATE uploads SET result_gz=? WHERE id=?", (gzip.compress(json.dumps(result, default=str).encode()), upload_id))

    def update_summary(self, upload_id: str, result: dict):
        """Rewrite the summary row of every batch of an upload from a new analysis (predictions, actuals, counts,
        batch start). The upload time, the calibration flag, the reference flag and the note are kept."""
        with self._conn() as c:
            for bid, b in result.get("batches", {}).items():
                c.execute("UPDATE batches SET current_phase=?, progress=?, complete=?, pred_ph=?, ph_lo=?, ph_hi=?, pred_sg=?, sg_lo=?, sg_hi=?, "
                          "raw_pred_ph=?, raw_pred_sg=?, actual_ph=?, actual_sg=?, actual_source=?, n_critical=?, n_warning=?, n_info=?, "
                          "status=?, reliability=?, batch_start=? WHERE upload_id=? AND batch_id=?",
                          (*self._summary(b), b.get("batch_start"), upload_id, bid))

    def get_file(self, upload_id: str):
        with self._conn() as c:
            r = c.execute("SELECT filename, file_gz FROM uploads WHERE id=?", (upload_id,)).fetchone()
        if not r or not r["file_gz"]:
            return None, None
        return r["filename"], gzip.decompress(r["file_gz"])

    def delete(self, upload_id: str):
        with self._conn() as c:
            c.execute("DELETE FROM batches WHERE upload_id=?", (upload_id,))
            c.execute("DELETE FROM uploads WHERE id=?", (upload_id,))
        self.compact()

    def compact(self) -> bool:
        """Give the space of deleted uploads back to the disk (SQLite keeps it in the file otherwise).
        Skipped, without an error, while another connection is writing."""
        try:
            c = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            try:
                c.execute("VACUUM")
            finally:
                c.close()
            return True
        except sqlite3.Error:
            return False

    def orphan_uploads(self) -> list:
        """Uploads with no batch row: failed analyses, not shown on the History page (id, time, file name, stored MB)."""
        with self._conn() as c:
            rows = c.execute("SELECT u.id, u.uploaded_at, u.filename, COALESCE(length(u.file_gz), 0) + COALESCE(length(u.result_gz), 0) AS n "
                             "FROM uploads u WHERE NOT EXISTS (SELECT 1 FROM batches b WHERE b.upload_id = u.id) ORDER BY u.uploaded_at").fetchall()
        return [{"id": r["id"], "uploaded_at": r["uploaded_at"], "filename": r["filename"], "mb": round(r["n"] / 1048576, 1)} for r in rows]

    def set_calibration_flag(self, upload_id: str, batch_id: str, use: bool):
        with self._conn() as c:
            c.execute("UPDATE batches SET use_for_calibration=? WHERE upload_id=? AND batch_id=?", (1 if use else 0, upload_id, batch_id))

    def calibration_rows(self) -> list:
        """Batches with an actual value that may be used for plant calibration (real data only)."""
        with self._conn() as c:
            rows = c.execute("SELECT b.batch_id, b.upload_id, b.analysed_at, b.current_phase, b.raw_pred_ph, b.raw_pred_sg, b.actual_ph, b.actual_sg, "
                             "b.is_reference, b.batch_start, u.filename FROM batches b JOIN uploads u ON u.id=b.upload_id "
                             "WHERE b.use_for_calibration=1 AND (b.actual_ph IS NOT NULL OR b.actual_sg IS NOT NULL) "
                             "ORDER BY b.analysed_at").fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        rows = self.list_batches(5000)
        n = len(rows)
        with_actual = [r for r in rows if r["actual_ph"] is not None or r["actual_sg"] is not None]
        return {"n_uploads": len({r["upload_id"] for r in rows}), "n_batches": n, "n_with_actual": len(with_actual),
                "n_critical": sum(1 for r in rows if r["status"] == "critical"),
                "n_complete": sum(1 for r in rows if r["complete"]),
                "last_upload": rows[0]["uploaded_at"] if rows else None}

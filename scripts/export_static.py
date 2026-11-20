"""
Export a self-contained HTML preview of the dashboard with one analysed sample embedded (no server needed).

    python scripts/export_static.py [sample.zip] [out.html]
"""
import json, pathlib, sys
import _path  # noqa: F401
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
import server  # noqa: E402
from cdc_twin.predict import knowledge_payload, to_json  # noqa: E402
from cdc_twin.explain import phase_explanations, MODEL_STEPS  # noqa: E402
from cdc_twin import calibration as calib  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
src = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "data" / "sample_upload" / "sample_real_batch_04267.zip")
out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / "docs" / "static_preview.html")
app = server.create_app(ROOT / "models", ROOT / "data" / "_static_preview.db", seed=True)
eng = server.ENGINE
res = eng.analyze_upload(src.read_bytes() if src.suffix == ".zip" else src, src.name)
res["uploaded_at"] = "preview"
kb = knowledge_payload(eng)
kb["explanations"] = phase_explanations(); kb["model_steps"] = [{"title": t, "text": x, "icon": i} for t, x, i in MODEL_STEPS]
kb["calibration"] = calib.compute(eng.calibration_rows)
hist = {"uploads": server.HIST.list_uploads(50), "stats": server.HIST.stats(), "calibration": kb["calibration"]}
for u in hist["uploads"]:
    u.pop("result_gz", None)
for b in res["batches"].values():
    b["records"] = b["records"][:0]
payload = {"knowledge": kb, "result": res, "history": hist}
html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")   # the page is UTF-8; the Windows default codec cannot read it
inject = "<script>window.CDC_STATIC = " + to_json(payload).replace("</", "<\\/") + ";</script>\n<script>"
marker = "<script>\n/* ===="
if marker not in html:
    raise SystemExit("index.html: the main <script> block was not found - the static preview was NOT written")
html = html.replace(marker, inject + "\n/* ====", 1)
out.write_text(html, encoding="utf-8")
print(f"{out} ({out.stat().st_size/1e6:.2f} MB)")

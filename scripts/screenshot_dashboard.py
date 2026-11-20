"""Open the running dashboard in headless Chromium, run a sample through the job flow and screenshot every page."""
import sys, pathlib, time
import _path  # noqa: F401
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"; OUT.mkdir(parents=True, exist_ok=True)
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8050"
SAMPLE = sys.argv[2] if len(sys.argv) > 2 else "sample_in_progress_phase11.zip"
TAG = sys.argv[3] if len(sys.argv) > 3 else "v2"

with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_page(viewport={"width": 1500, "height": 980})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.goto(URL + "#home"); pg.wait_for_selector(".hero", timeout=30000); time.sleep(1.5)
    pg.screenshot(path=str(OUT / f"{TAG}_home.png"), full_page=True)
    pg.goto(URL + "#analyze"); pg.wait_for_selector(".drop"); time.sleep(0.5)
    pg.screenshot(path=str(OUT / f"{TAG}_analyze.png"), full_page=False)
    pg.click(f".sample[data-s='{SAMPLE}']")
    pg.wait_for_selector(".proc", timeout=10000); time.sleep(1.3)
    pg.screenshot(path=str(OUT / f"{TAG}_processing.png"), full_page=False)
    # Simple view lands on the Home summary after a check, Expert view on the live view - wait for either, then open the live view
    pg.wait_for_function("!document.querySelector('.overlay') && document.querySelector('.hero.verdict h1, .twin')", timeout=120000)
    pg.goto(URL + "#twin"); pg.wait_for_selector(".twin", timeout=30000); time.sleep(1.2)
    pg.screenshot(path=str(OUT / f"{TAG}_twin.png"), full_page=True)
    for route in ("predict", "anomalies", "golden", "phases", "phase/11", "history", "model", "help", "validation"):
        pg.goto(URL + "#" + route); time.sleep(1.0)
        pg.screenshot(path=str(OUT / f"{TAG}_{route.replace('/', '_')}.png"), full_page=True)
    br.close()
print("screenshots in", OUT, "| page errors:", errors)

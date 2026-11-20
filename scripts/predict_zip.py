"""
Command-line analysis of a batch ZIP / xlsx / csv (no server needed).

    python scripts/predict_zip.py data/sample_upload/sample_real_batch_04267.zip
    python scripts/predict_zip.py my_batch.zip --json out.json --actual-ph 9.7 --actual-sg 1.62
"""
from __future__ import annotations
import argparse, json, pathlib, sys
import _path  # noqa: F401
from cdc_twin.predict import Engine, to_json

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--models", default=str(ROOT / "models"))
    ap.add_argument("--json", help="write the full result JSON here")
    ap.add_argument("--actual-ph", type=float); ap.add_argument("--actual-sg", type=float)
    ap.add_argument("--batch", help="apply the actual values to this batch id (default: all)")
    a = ap.parse_args()
    eng = Engine(a.models)
    res0 = eng.analyze_upload(a.path, pathlib.Path(a.path).name)
    actuals = None
    if a.actual_ph is not None or a.actual_sg is not None:
        ids = [a.batch] if a.batch else res0.get("batch_ids", [])
        actuals = {b: {"ph": a.actual_ph, "sg": a.actual_sg} for b in ids}
    res = eng.analyze_upload(a.path, pathlib.Path(a.path).name, actuals) if actuals else res0
    if not res.get("ok"):
        print("FAILED:", res.get("error")); sys.exit(1)
    print(f"file: {res['filename']}   batches: {res['batch_ids']}")
    for f in res["validation"]["files"]:
        print(f"  {f['status']:8s} {f['name']}  {f.get('reason', '')}")
    for bid, b in res["batches"].items():
        print("=" * 90)
        if not b.get("ok"):
            print(f"batch {bid}: {b.get('error')}"); continue
        print(f"BATCH {bid}   phase {b['current_phase']}/14 - {b['current_phase_name']}")
        print(f"  progress {b['progress_pct']} %   complete={b['status']['complete']}   process status: {b['process_status']['text']} [{b['process_status']['level']}]")
        print(f"  reliability: {b['reliability']['level']} ({b['reliability']['reason']})")
        for t in ("ph", "sg"):
            p = b["prediction"][t]
            if p.get("value") is None:
                print(f"  predicted {t}: n/a ({p.get('note')})"); continue
            sp = b["prediction"][f"{t}_spec"]
            print(f"  predicted final {t.upper():2s}: {p['value']}  90% [{p['lo']}, {p['hi']}]  model={p['model']}  in-spec={sp.get('in_spec')}")
        if b["actual"].get("ph") is not None or b["actual"].get("sg") is not None:
            print(f"  actual: pH {b['actual'].get('ph')}  SG {b['actual'].get('sg')}  ({b['actual'].get('source')})")
            for t, ev in (b["evaluation"] or {}).items():
                last = ev["by_phase"][-1]
                print(f"    {t}: error at phase {last['phase']} = {last['error']:+.4f} (within 90 % interval: {last['within_90']})")
        print(f"  anomalies: {b['anomaly_summary']}")
        for an in b["anomalies"]:
            obs = an['observed'] if not isinstance(an['observed'], dict) else json.dumps(an['observed'])
            print(f"    [{an['severity']:8s}] {an['category']:7s} P{an['phase'] or '-'} {an['variable']}: {obs}  -> {an['reason']}")
            if an.get("recommendation"):
                print(f"               recommend: {an['recommendation']}")
        print("  prediction trend (phase: pH / SG):", "  ".join(f"{e['phase']}: {e['pred_ph'].get('value')}/{e['pred_sg'].get('value')}" for e in b["timeline"]))
    if a.json:
        pathlib.Path(a.json).write_text(to_json(res))
        print("json written to", a.json)


if __name__ == "__main__":
    main()

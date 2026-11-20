import pathlib, json
import numpy as np
import pandas as pd
import _path  # noqa: F401
from cdc_twin.predict import Engine

ROOT = pathlib.Path(".").resolve()
batches_dir = pathlib.Path(r"C:\Users\Prajeet.desai\Downloads\testing_batches")
eng = Engine(ROOT / "models")

results = []

for zip_path in sorted(batches_dir.glob("*.zip")):
    bid_name = zip_path.stem
    try:
        res = eng.analyze_upload(str(zip_path), zip_path.name)
        if not res.get("ok"):
            results.append({"batch": bid_name, "status": "ERROR", "error": res.get("error")})
            continue
        
        for bid, b in res["batches"].items():
            act_ph = b["actual"].get("ph")
            act_sg = b["actual"].get("sg")
            pred_ph = b["prediction"]["ph"].get("value")
            pred_sg = b["prediction"]["sg"].get("value")
            lo_ph = b["prediction"]["ph"].get("lo")
            hi_ph = b["prediction"]["ph"].get("hi")
            lo_sg = b["prediction"]["sg"].get("lo")
            hi_sg = b["prediction"]["sg"].get("hi")
            cur_phase = b.get("current_phase")
            n_phases = len(b.get("timeline", []))
            
            p9 = b["features"].get("p9_pcc_total_kg")
            p10 = b["features"].get("p10_tio2_kg")
            p14_hold = b["features"].get("p14_hold_min")
            p14_drop = b["features"].get("p14_drop_kg")
            
            diff_ph = (pred_ph - act_ph) if (pred_ph is not None and act_ph is not None) else None
            diff_sg = (pred_sg - act_sg) if (pred_sg is not None and act_sg is not None) else None
            
            results.append({
                "batch": bid,
                "file": zip_path.name,
                "phases": f"{cur_phase}/14",
                "timeline_len": n_phases,
                "act_ph": act_ph,
                "pred_ph": pred_ph,
                "diff_ph": round(diff_ph, 4) if diff_ph is not None else None,
                "lo_ph": lo_ph,
                "hi_ph": hi_ph,
                "act_sg": act_sg,
                "pred_sg": pred_sg,
                "diff_sg": round(diff_sg, 4) if diff_sg is not None else None,
                "lo_sg": lo_sg,
                "hi_sg": hi_sg,
                "p9_pcc": round(p9, 1) if p9 is not None else None,
                "p10_tio2": round(p10, 2) if p10 is not None else None,
                "p14_hold": round(p14_hold, 1) if p14_hold is not None else None,
                "p14_drop": round(p14_drop, 1) if p14_drop is not None else None,
                "evaluation": b.get("evaluation")
            })
    except Exception as ex:
        results.append({"batch": bid_name, "status": "EXCEPTION", "error": str(ex)})

print("BATCH EVALUATION SUMMARY:")
print("=" * 115)
fmt = "{:<8} | {:<7} | {:<7} | {:<7} | {:<7} | {:<7} | {:<7} | {:<7} | {:<8} | {:<8} | {:<8}"
print(fmt.format("Batch", "Phases", "Act pH", "Pred pH", "Diff pH", "Act SG", "Pred SG", "Diff SG", "P9 PCC", "P10 TiO2", "P14 Drop"))
print("-" * 115)
for r in results:
    if "error" in r:
        print(f"{r['batch']:<8} | ERROR: {r['error']}")
    else:
        print(fmt.format(
            str(r["batch"]),
            str(r["phases"]),
            f"{r['act_ph']:.3f}" if r["act_ph"] is not None else "N/A",
            f"{r['pred_ph']:.3f}" if r["pred_ph"] is not None else "N/A",
            f"{r['diff_ph']:+.3f}" if r["diff_ph"] is not None else "N/A",
            f"{r['act_sg']:.3f}" if r["act_sg"] is not None else "N/A",
            f"{r['pred_sg']:.3f}" if r["pred_sg"] is not None else "N/A",
            f"{r['diff_sg']:+.4f}" if r["diff_sg"] is not None else "N/A",
            f"{r['p9_pcc']}" if r["p9_pcc"] is not None else "N/A",
            f"{r['p10_tio2']}" if r["p10_tio2"] is not None else "N/A",
            f"{r['p14_drop']}" if r["p14_drop"] is not None else "N/A"
        ))

# Aggregate metrics
valid_ph = [r for r in results if r.get("diff_ph") is not None]
valid_sg = [r for r in results if r.get("diff_sg") is not None]

if valid_ph:
    ph_errors = [r["diff_ph"] for r in valid_ph]
    ph_mae = np.mean(np.abs(ph_errors))
    ph_rmse = np.sqrt(np.mean(np.square(ph_errors)))
    ph_mape = np.mean(np.abs(ph_errors) / [r["act_ph"] for r in valid_ph]) * 100
    ph_within_90 = sum(1 for r in valid_ph if r["lo_ph"] <= r["act_ph"] <= r["hi_ph"]) / len(valid_ph) * 100
    print("\nOVERALL pH ACCURACY METRICS (across all batches with actuals):")
    print(f"  Count: {len(valid_ph)} batches")
    print(f"  MAE  : {ph_mae:.4f} pH units")
    print(f"  RMSE : {ph_rmse:.4f} pH units")
    print(f"  MAPE : {ph_mape:.2f} %")
    print(f"  Coverage within 90% CI: {ph_within_90:.1f} %")

if valid_sg:
    sg_errors = [r["diff_sg"] for r in valid_sg]
    sg_mae = np.mean(np.abs(sg_errors))
    sg_rmse = np.sqrt(np.mean(np.square(sg_errors)))
    sg_mape = np.mean(np.abs(sg_errors) / [r["act_sg"] for r in valid_sg]) * 100
    sg_within_90 = sum(1 for r in valid_sg if r["lo_sg"] <= r["act_sg"] <= r["hi_sg"]) / len(valid_sg) * 100
    print("\nOVERALL SG ACCURACY METRICS (across all batches with actuals):")
    print(f"  Count: {len(valid_sg)} batches")
    print(f"  MAE  : {sg_mae:.4f} g/cc")
    print(f"  RMSE : {sg_rmse:.4f} g/cc")
    print(f"  MAPE : {sg_mape:.2f} %")
    print(f"  Coverage within 90% CI: {sg_within_90:.1f} %")

with open("scratch_batch_eval.json", "w") as fp:
    json.dump(results, fp, indent=2, default=str)

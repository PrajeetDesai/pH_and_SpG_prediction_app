"""Write docs/MODEL_CARD.md from models/metrics.json (+ the real-batch check and, if present, models/holdout_test_eval.json)
so the card always matches the artifacts."""
from __future__ import annotations
import json, pathlib
import _path  # noqa: F401
from cdc_twin.predict import Engine
from cdc_twin.synth import LABEL_MODEL, ANOMALY_RATES

ROOT = pathlib.Path(__file__).resolve().parents[1]
M = json.loads((ROOT / "models" / "metrics.json").read_text())
s = M["summary"]
SYNTHETIC = "synthetic" in str(s.get("data_label", "")).lower()
eng = Engine(ROOT / "models")
real = eng.analyze_upload(ROOT / "data" / "sample_upload" / "sample_real_batch_04267.zip", "sample_real_batch_04267.zip")["batches"]["04267"]
HOLD = ROOT / "models" / "holdout_test_eval.json"
hold = json.loads(HOLD.read_text()) if HOLD.exists() else None


def table(t):
    rows = ["| Phase | Selected model | CV MAE | CV RMSE | CV R² | Mean RMSE | Physics RMSE | Constrained GBM RMSE | Hold-out RMSE | Interval | 90 % cov. | 50 % cov. |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    d = 3 if t == "ph" else 4
    for k in sorted(M["per_phase"], key=int):
        r = M["per_phase"][k][t]; b = r["models"][r["selected"]]; mono = r["models"].get("hybrid_hgb_mono", r["models"].get("hgb_mono", {"cv": {"rmse": float("nan")}}))
        rows.append(f"| {k} | {r['selected']} | {b['cv']['mae']:.{d}f} | {b['cv']['rmse']:.{d}f} | {b['cv']['r2']:.2f} | {r['models']['mean']['cv']['rmse']:.{d}f} | "
                    f"{r['models']['physics']['cv']['rmse']:.{d}f} | {mono['cv']['rmse']:.{d}f} | {b['holdout']['rmse']:.{d}f} | {r.get('interval_kind','global')} | {r['holdout_coverage']['90']*100:.0f} % | {r['holdout_coverage']['50']*100:.0f} % |")
    return "\n".join(rows)


def candidates(t, k="14"):
    r = M["per_phase"][k][t]; d = 3 if t == "ph" else 4
    rows = ["| Candidate | CV MAE | CV RMSE | CV R² | Hold-out RMSE |", "|---|---|---|---|---|"]
    for n, m in r["models"].items():
        rows.append(f"| {n} | {m['cv']['mae']:.{d}f} | {m['cv']['rmse']:.{d}f} | {m['cv']['r2']:.2f} | {m['holdout']['rmse']:.{d}f} |")
    return "\n".join(rows)


def holdout_table():
    if not hold:
        return "_No independent test set recorded (models/holdout_test_eval.json missing)._"
    rows = ["| Batch | actual pH | predicted | error | actual SG | predicted | error | prior batches used |", "|---|---|---|---|---|---|---|---|"]
    for r in hold["rows"]:
        rows.append(f"| {r['batch']} | {r['act_ph']:.3f} | {r['pred_ph']:.3f} | {r['pred_ph']-r['act_ph']:+.3f} | {r['act_sg']:.4f} | {r['pred_sg']:.4f} | {r['pred_sg']-r['act_sg']:+.4f} | {r.get('n_recent', 0)} |")
    m = hold["metrics"]
    rows.append("")
    rows.append("| | pH | SG |")
    rows.append("|---|---|---|")
    for key, lbl in (("mae", "MAE"), ("rmse", "RMSE"), ("bias", "mean error"), ("mean_baseline_rmse", "RMSE of predicting the training mean"), ("within90", "actuals inside the 90 % interval")):
        rows.append(f"| {lbl} | {m['ph'][key]} | {m['sg'][key]} |")
    before = hold.get("before")
    if before:
        rows.append("")
        rows.append("| Same 15 batches | pH MAE | pH within ±0.05 | SG MAE | SG within ±0.003 | SG actual inside 90 % interval |")
        rows.append("|---|---|---|---|---|---|")
        for lbl, mm in (("previous model (synthetic training data)", before), ("this model", m)):
            rows.append(f"| {lbl} | {mm['ph']['mae']} | {mm['ph']['within_tol']} | {mm['sg']['mae']} | {mm['sg']['within_tol']} | {mm['sg']['within90']} |")
    later = hold.get("later")
    if later and later.get("rows"):
        n = len(later["rows"])
        rows.append("")
        rows.append(f"**Second test: {n} later batches** uploaded to the dashboard ({min(r['batch_start'] for r in later['rows'])[:10]} → "
                    f"{max(r['batch_start'] for r in later['rows'])[:10]}), all after the training export. 'Previous model' is the prediction the dashboard stored at upload time.")
        rows.append("")
        rows.append("| Batch | start | actual pH | previous model | this model | actual SG | previous model | this model |")
        rows.append("|---|---|---|---|---|---|---|---|")
        for r in later["rows"]:
            rows.append(f"| {r['batch']} | {r['batch_start'][:10]} | {r['act_ph']:.3f} | {r['old_ph']:.3f} | {r['pred_ph']:.3f} | {r['act_sg']:.3f} | {r['old_sg']:.4f} | {r['pred_sg']:.4f} |")
        rows.append("")
        rows.append("| | pH MAE | pH within ±0.05 | SG MAE | SG within ±0.003 |")
        rows.append("|---|---|---|---|---|")
        for lbl, mm in (("previous model", later["metrics_old"]), ("this model", later["metrics_new"])):
            rows.append(f"| {lbl} | {mm['ph']['mae']} | {mm['ph']['within_tol']} | {mm['sg']['mae']} | {mm['sg']['within_tol']} |")
    return "\n".join(rows)


ev = real["evaluation"]
real_rows = "\n".join(f"| {e['phase']} | {ev['ph']['by_phase'][i]['pred']:.3f} | {ev['ph']['by_phase'][i]['error']:+.3f} | {ev['sg']['by_phase'][i]['pred']:.4f} | {ev['sg']['by_phase'][i]['error']:+.4f} |"
                      for i, e in enumerate(real["timeline"]))

intro_synthetic = """> **Read this first.** The attachments contain two fully labelled real batches (04267 and 04380). The 595-batch history
> cited in the recipe PDF was not supplied. The numbers below were therefore obtained on a **synthetic demonstration
> dataset** (`cdc_twin/synth.py`) generated from the documented envelope and failure modes. They prove that the
> pipeline trains, validates by batch, calibrates intervals and recovers a known relationship — they say **nothing
> about how predictable the real plant is**. Re-run `python scripts/train.py --data <real export> --label plant-history`
> and this card is regenerated from the real metrics by `python scripts/write_model_card.py`."""

intro_real = f"""> **Trained on real plant history.** The models were trained on the MES export of {s['n_batches']} real batches
> ({s['batch_date_range'][0][:10]} → {s['batch_date_range'][1][:10]}) with measured final pH / SG. {s.get('dropped_implausible_labels', 0)} batch(es) with an
> implausible label (e.g. a pH record of 0.0) were excluded. {len(s.get('empty_features', []))} step features that this export never records
> (no VAC / HEA / drive-percentage rows) are ignored. Validation is batch-grouped 5-fold CV plus a chronological hold-out of the
> last {s['n_holdout_batches']} batches, and an independent test on 15 batches that were kept out of training entirely (section 7)."""

real_check_note = ("The pH error of the synthetic model on this batch (≈ −0.15) showed that the synthetic label model does not reproduce real pH variation."
                   if SYNTHETIC else
                   "Batch 04267 (August 2026) lies inside the training period of the real history, so this is a consistency check, not an independent test; "
                   "the independent test is section 7.")

synthetic_section = f"""## 8. Synthetic label model (assumptions, for transparency)

Documented terms: `ph_per_kg_silicate = {LABEL_MODEL['ph_per_kg_silicate']}` ([PFD] Phase-7) and SG = ρ_ideal(1−ε_air) ([PDF] 3.2).
All other coefficients are assumptions that give the documented *direction* a magnitude:

```json
{json.dumps(LABEL_MODEL, indent=1)}
```

Injected failure-mode rates per batch:

```json
{json.dumps(ANOMALY_RATES, indent=1)}
```
""" if SYNTHETIC else """## 8. What limits the accuracy on real data

* Final pH varies by only ±0.055 (1 sd) across the real history, and the step records (charges, gate values, durations) explain
  under 10 % of that variance: the plant runs the recipe within tight bands, so the remaining variation comes from inputs the MES
  export does not carry (raw-material lot potency, water chemistry, pH-probe calibration). These move slowly, which is why the
  **recent plant history** features (measured pH / SG of the preceding batches, lag-1 autocorrelation 0.54) are the strongest
  predictors. Results older than 3 days are not used (the correlation has mostly faded by then), so a batch that starts after a long
  stop, or whose predecessors have no lab result in the system, is predicted from its step records only and is less accurate.
* Final SG varies by ±0.0034 (1 sd), close to the ±0.005 reporting resolution of the SPG record, so most of the remaining error is
  measurement rounding.
"""

md = f"""# Model card — CDC final pH / SG phase-wise predictor

**Training data label:** `{s['data_label']}`
**Trained:** {s['trained_at']} · {s['n_batches']} batches ({s['batch_date_range'][0]} → {s['batch_date_range'][1]}), {s['n_rows']} batch×phase rows
**Validation:** {s['validation']}
**Targets:** final pH (release spec 9.00–10.30, nominal 9.65) and final specific gravity (release 1.550–1.650, QA 1.580–1.660, nominal 1.620)

{intro_synthetic if SYNTHETIC else intro_real}

## 1. What is predicted, and when

For each phase k = 1…14 a separate model predicts the *final* pH and SG from the features available through phase k
(`cdc_twin/features.py`; PHC/SPG checks are never inputs — see `tests/test_pipeline.py::test_no_leakage_from_future_phases`)
plus two inputs that describe the plant rather than the batch:

* the **recent plant history**: the measured final pH / SG of the batches that started in the 3 days before this one (exponentially
  weighted mean, last value, mean of the last 5, and the gap in hours, capped at 24 h). They come from the results shipped with the
  models (`models/plant_results.csv`, every labelled batch of the training export), the dashboard's history store and batches
  analysed earlier in the same upload. Each batch counts once; the batch being analysed never sees its own result. When nothing is
  known for the last 3 days these inputs are filled with their training medians and the step records carry the prediction.
* the **compounding train** (INOCM1 / INOCM3).

A later phase never uses a model that is less accurate than an earlier phase's: everything an earlier model uses is already known
later, so where an earlier phase's model has the lower cross-validated error, the later phase keeps it (fed with the inputs of its own
phase). The phases where this happened are listed in section 2 as "(phase j model)".

Candidate models per (phase, target): mean baseline · documented-physics prior · ridge · ridge with its strength tuned by
leave-one-out (`ridge_cv`) · random forest · gradient
boosting · **physics-constrained gradient boosting** (HistGradientBoosting with monotonic constraints in the
documented directions, e.g. silicate ↑ → pH ↑, SLS-gate temperature ↑ → SG ↓, de-aeration hold ↑ → SG ↑) · **hybrids**
(physics prior + ridge / GBR / constrained GBR on the residual). The model with the lowest batch-grouped CV RMSE is kept.

Two interval estimators are built for the kept model — global out-of-fold residual quantiles and conditional quantile
bands (quantile HistGradientBoosting fitted on the OOF residuals) — and the better-calibrated one on the hold-out is used
(column *Interval* below).

**Adaptive plant calibration** (`cdc_twin/calibration.py`): every real batch whose actual pH / SG becomes known adds a
residual (actual − raw model). New predictions receive the shrunk mean residual as an offset (Σr / (n+1)) and, from n ≥ 3,
an interval no narrower than 1.645 × the robust SD of the residuals. The batch being analysed is always excluded
(leave-one-out); synthetic samples are never used. The raw model value stays visible next to the calibrated one.

## 2. Phase-wise performance — final pH

{table('ph')}

## 3. Phase-wise performance — final specific gravity

{table('sg')}

## 4. All candidates at phase 14

pH:

{candidates('ph')}

SG:

{candidates('sg')}

## 5. Uncertainty and calibration

Prediction intervals are the 5–95 % (and 25–75 %) quantiles of the out-of-fold residuals of the selected model, per
phase. Coverage is then measured on the chronological hold-out ({s['n_holdout_batches']} most recent batches) — a
well-calibrated 90 % interval should cover ≈ 90 % of hold-out actuals. The tables above report the measured coverage.

## 6. Check against the real batch 04267

| Phase | pred pH | error | pred SG | error |
|---|---|---|---|---|
{real_rows}

Actual: pH 9.78, SG 1.62 (MES PHC/SPG records, 2 decimals → ±0.005 resolution). {real_check_note}

## 7. Independent test — 15 batches kept out of training

{holdout_table()}

{synthetic_section}
## 9. Known limitations

* The MES step export carries no continuous sensor trends (no TT-135 water temperature, no steam pressure, no motor
  current). Features are therefore step-level (gate values, charges, durations). The documents name motor current as a
  hydration proxy and steam pressure as the heating-lag cause; neither can be used until exported.
* ρ_ideal uses the documented component densities plus one calibrated effective density (1,199.7 kg/m³) for the
  components the documents do not quantify — a calibration, flagged in `knowledge.py`.
* Early-phase predictions (1–6) carry the full historical spread; the dashboard says so instead of narrowing the band.
* XGBoost/LightGBM were not available offline; scikit-learn GBR/RF are used. Swapping is a one-line change in `model.py`.
"""
(ROOT / "docs" / "MODEL_CARD.md").write_text(md, encoding="utf-8")
print("docs/MODEL_CARD.md written")

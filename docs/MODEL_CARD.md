# Model card — CDC final pH / SG phase-wise predictor

**Training data label:** `real plant batches (1,466, June-September 2026)`
**Trained:** 2026-11-19 20:28:30 · 1466 batches (2026-06-16 14:47:55 → 2026-09-05 23:12:21), 20524 batch×phase rows
**Validation:** GroupKFold(5) by batch id + chronological hold-out of the last 293 batches
**Targets:** final pH (release spec 9.00–10.30, nominal 9.65) and final specific gravity (release 1.550–1.650, QA 1.580–1.660, nominal 1.620)

> **Trained on real plant history.** The models were trained on the MES export of 1466 real batches
> (2026-06-16 → 2026-09-05) with measured final pH / SG. 1 batch(es) with an
> implausible label (e.g. a pH record of 0.0) were excluded. 12 step features that this export never records
> (no VAC / HEA / drive-percentage rows) are ignored. Validation is batch-grouped 5-fold CV plus a chronological hold-out of the
> last 293 batches, and an independent test on 15 batches that were kept out of training entirely (section 7).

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

| Phase | Selected model | CV MAE | CV RMSE | CV R² | Mean RMSE | Physics RMSE | Constrained GBM RMSE | Hold-out RMSE | Interval | 90 % cov. | 50 % cov. |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | ridge | 0.033 | 0.044 | 0.38 | 0.055 | 0.068 | 0.046 | 0.039 | conditional | 90 % | 48 % |
| 2 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.068 | 0.046 | 0.039 | conditional | 90 % | 48 % |
| 3 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.068 | 0.046 | 0.039 | conditional | 90 % | 48 % |
| 4 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.068 | 0.046 | 0.039 | conditional | 90 % | 48 % |
| 5 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.068 | 0.046 | 0.039 | conditional | 90 % | 48 % |
| 6 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.068 | 0.046 | 0.039 | conditional | 90 % | 48 % |
| 7 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.053 | 0.039 | conditional | 90 % | 48 % |
| 8 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.053 | 0.039 | conditional | 90 % | 48 % |
| 9 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.056 | 0.039 | conditional | 90 % | 48 % |
| 10 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.056 | 0.039 | conditional | 90 % | 48 % |
| 11 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.056 | 0.039 | conditional | 90 % | 48 % |
| 12 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.057 | 0.039 | conditional | 90 % | 48 % |
| 13 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.056 | 0.039 | conditional | 90 % | 48 % |
| 14 | ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.055 | 0.099 | 0.056 | 0.039 | conditional | 90 % | 48 % |

## 3. Phase-wise performance — final specific gravity

| Phase | Selected model | CV MAE | CV RMSE | CV R² | Mean RMSE | Physics RMSE | Constrained GBM RMSE | Hold-out RMSE | Interval | 90 % cov. | 50 % cov. |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | ridge | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0036 | 0.0034 | 0.0032 | conditional | 88 % | 42 % |
| 2 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 3 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 4 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 5 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 6 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 7 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 8 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 9 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 10 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 11 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0062 | 0.0035 | 0.0032 | conditional | 88 % | 42 % |
| 12 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0063 | 0.0036 | 0.0032 | conditional | 88 % | 42 % |
| 13 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0063 | 0.0036 | 0.0032 | conditional | 88 % | 42 % |
| 14 | ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0034 | 0.0063 | 0.0036 | 0.0032 | conditional | 88 % | 42 % |

## 4. All candidates at phase 14

pH:

| Candidate | CV MAE | CV RMSE | CV R² | Hold-out RMSE |
|---|---|---|---|---|
| mean | 0.042 | 0.055 | -0.00 | 0.049 |
| physics | 0.085 | 0.099 | -2.22 | 0.089 |
| ridge | 0.035 | 0.061 | -0.23 | 0.040 |
| ridge_cv | 0.034 | 0.053 | 0.08 | 0.040 |
| hybrid_ridge | 0.035 | 0.061 | -0.23 | 0.040 |
| rf | 0.034 | 0.045 | 0.34 | 0.040 |
| gbr | 0.034 | 0.046 | 0.32 | 0.042 |
| hgb_mono | 0.035 | 0.046 | 0.30 | 0.042 |
| hybrid_gbr | 0.035 | 0.046 | 0.30 | 0.043 |
| hybrid_hgb_mono | 0.043 | 0.056 | -0.02 | 0.056 |
| ridge (phase 1 model) | 0.033 | 0.044 | 0.38 | 0.039 |

SG:

| Candidate | CV MAE | CV RMSE | CV R² | Hold-out RMSE |
|---|---|---|---|---|
| mean | 0.0026 | 0.0034 | -0.00 | 0.0035 |
| physics | 0.0030 | 0.0063 | -2.38 | 0.0066 |
| ridge | 0.0024 | 0.0033 | 0.04 | 0.0033 |
| ridge_cv | 0.0024 | 0.0032 | 0.09 | 0.0033 |
| hybrid_ridge | 0.0025 | 0.0033 | 0.04 | 0.0033 |
| rf | 0.0024 | 0.0032 | 0.10 | 0.0032 |
| gbr | 0.0025 | 0.0033 | 0.05 | 0.0033 |
| hgb_mono | 0.0025 | 0.0033 | 0.04 | 0.0032 |
| hybrid_gbr | 0.0025 | 0.0033 | 0.04 | 0.0033 |
| hybrid_hgb_mono | 0.0026 | 0.0036 | -0.11 | 0.0033 |
| ridge (phase 1 model) | 0.0024 | 0.0032 | 0.12 | 0.0032 |

## 5. Uncertainty and calibration

Prediction intervals are the 5–95 % (and 25–75 %) quantiles of the out-of-fold residuals of the selected model, per
phase. Coverage is then measured on the chronological hold-out (293 most recent batches) — a
well-calibrated 90 % interval should cover ≈ 90 % of hold-out actuals. The tables above report the measured coverage.

## 6. Check against the real batch 04267

| Phase | pred pH | error | pred SG | error |
|---|---|---|---|---|
| 1 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 2 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 3 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 4 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 5 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 6 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 7 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 8 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 9 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 10 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 11 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 12 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 13 | 9.688 | -0.091 | 1.6176 | -0.0024 |
| 14 | 9.688 | -0.091 | 1.6176 | -0.0024 |

Actual: pH 9.78, SG 1.62 (MES PHC/SPG records, 2 decimals → ±0.005 resolution). Batch 04267 (August 2026) lies inside the training period of the real history, so this is a consistency check, not an independent test; the independent test is section 7.

## 7. Independent test — 15 batches kept out of training

| Batch | actual pH | predicted | error | actual SG | predicted | error | prior batches used |
|---|---|---|---|---|---|---|---|
| 3533 | 9.672 | 9.684 | +0.012 | 1.6200 | 1.6214 | +0.0014 | 50 |
| 3597 | 9.622 | 9.638 | +0.016 | 1.6220 | 1.6226 | +0.0006 | 50 |
| 3696 | 9.590 | 9.621 | +0.031 | 1.6280 | 1.6224 | -0.0056 | 50 |
| 3996 | 9.727 | 9.708 | -0.019 | 1.6170 | 1.6183 | +0.0013 | 50 |
| 4053 | 9.783 | 9.722 | -0.061 | 1.6220 | 1.6206 | -0.0014 | 50 |
| 4090 | 9.714 | 9.689 | -0.025 | 1.6180 | 1.6199 | +0.0019 | 50 |
| 4093 | 9.620 | 9.621 | +0.001 | 1.6160 | 1.6231 | +0.0071 | 50 |
| 4099 | 9.580 | 9.580 | +0.000 | 1.6250 | 1.6237 | -0.0013 | 50 |
| 4101 | 9.527 | 9.582 | +0.056 | 1.6220 | 1.6216 | -0.0004 | 50 |
| 4154 | 9.562 | 9.693 | +0.131 | 1.6200 | 1.6206 | +0.0006 | 50 |
| 4155 | 9.618 | 9.621 | +0.003 | 1.6190 | 1.6190 | +0.0000 | 50 |
| 4158 | 9.568 | 9.659 | +0.091 | 1.6150 | 1.6195 | +0.0045 | 50 |
| 4161 | 9.578 | 9.609 | +0.031 | 1.6140 | 1.6182 | +0.0042 | 50 |
| 4964 | 9.588 | 9.686 | +0.098 | 1.6200 | 1.6208 | +0.0008 | 0 |
| 5120 | 9.695 | 9.695 | +0.000 | 1.6220 | 1.6208 | -0.0012 | 0 |

| | pH | SG |
|---|---|---|
| MAE | 0.0383 | 0.00215 |
| RMSE | 0.0549 | 0.00298 |
| mean error | 0.0243 | 0.00083 |
| RMSE of predicting the training mean | 0.0919 | 0.0037 |
| actuals inside the 90 % interval | 87 % | 87 % |

| Same 15 batches | pH MAE | pH within ±0.05 | SG MAE | SG within ±0.003 | SG actual inside 90 % interval |
|---|---|---|---|---|---|
| previous model (synthetic training data) | 0.0742 | 40 % | 0.00413 | 33 % | 33 % |
| this model | 0.0383 | 67 % | 0.00215 | 73 % | 87 % |

**Second test: 10 later batches** uploaded to the dashboard (2026-10-14 → 2026-11-12), all after the training export. 'Previous model' is the prediction the dashboard stored at upload time.

| Batch | start | actual pH | previous model | this model | actual SG | previous model | this model |
|---|---|---|---|---|---|---|---|
| 5607 | 2026-10-16 | 9.691 | 9.588 | 9.724 | 1.621 | 1.6157 | 1.6182 |
| 5744 | 2026-10-25 | 9.650 | 9.656 | 9.687 | 1.622 | 1.6178 | 1.6209 |
| 6031 | 2026-11-07 | 9.630 | 9.626 | 9.708 | 1.619 | 1.6132 | 1.6184 |
| 5575 | 2026-10-14 | 9.705 | 9.593 | 9.685 | 1.620 | 1.6126 | 1.6187 |
| 6014 | 2026-11-06 | 9.648 | 9.667 | 9.678 | 1.622 | 1.6165 | 1.6135 |
| 5935 | 2026-11-04 | 9.705 | 9.602 | 9.658 | 1.605 | 1.6167 | 1.6181 |
| 6023 | 2026-11-07 | 9.712 | 9.516 | 9.662 | 1.620 | 1.6140 | 1.6164 |
| 5960 | 2026-11-05 | 9.672 | 9.612 | 9.698 | 1.617 | 1.6164 | 1.6137 |
| 6057 | 2026-11-12 | 9.622 | 9.580 | 9.691 | 1.619 | 1.6150 | 1.6207 |
| 5921 | 2026-11-03 | 9.619 | 9.631 | 9.694 | 1.619 | 1.6138 | 1.6207 |

| | pH MAE | pH within ±0.05 | SG MAE | SG within ±0.003 |
|---|---|---|---|---|
| previous model | 0.0657 | 5 of 10 | 0.00557 | 1 of 10 |
| this model | 0.0465 | 7 of 10 | 0.00377 | 6 of 10 |

## 8. What limits the accuracy on real data

* Final pH varies by only ±0.055 (1 sd) across the real history, and the step records (charges, gate values, durations) explain
  under 10 % of that variance: the plant runs the recipe within tight bands, so the remaining variation comes from inputs the MES
  export does not carry (raw-material lot potency, water chemistry, pH-probe calibration). These move slowly, which is why the
  **recent plant history** features (measured pH / SG of the preceding batches, lag-1 autocorrelation 0.54) are the strongest
  predictors. Results older than 3 days are not used (the correlation has mostly faded by then), so a batch that starts after a long
  stop, or whose predecessors have no lab result in the system, is predicted from its step records only and is less accurate.
* Final SG varies by ±0.0034 (1 sd), close to the ±0.005 reporting resolution of the SPG record, so most of the remaining error is
  measurement rounding.

## 9. Known limitations

* The MES step export carries no continuous sensor trends (no TT-135 water temperature, no steam pressure, no motor
  current). Features are therefore step-level (gate values, charges, durations). The documents name motor current as a
  hydration proxy and steam pressure as the heating-lag cause; neither can be used until exported.
* ρ_ideal uses the documented component densities plus one calibrated effective density (1,199.7 kg/m³) for the
  components the documents do not quantify — a calibration, flagged in `knowledge.py`.
* Early-phase predictions (1–6) carry the full historical spread; the dashboard says so instead of narrowing the band.
* XGBoost/LightGBM were not available offline; scikit-learn GBR/RF are used. Swapping is a one-line change in `model.py`.

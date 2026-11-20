"""
End-to-end analysis of an uploaded batch ZIP (or file): validation -> phase mapping -> phase-wise predictions ->
Golden comparison -> anomalies -> JSON for the dashboard / CLI.
"""
from __future__ import annotations
import json, pathlib, time
import numpy as np
import pandas as pd

from .ingest import read_zip, read_path, IngestResult, discover_batch_sources, parse_file, validate
from .phase_mapping import map_phases, batch_status
from .features import phase_feature_cache, features_through_phase, labels_from_records, FEATURE_DOC, recent_history_context, CONTEXT_FEATURES
from .physics import rho_ideal_from_masses, ph_prior, spec_status, entrained_air_from_sg
from .golden import compare, load as load_env
from .anomaly import process_anomalies, time_anomalies, quality_anomalies, data_quality_anomalies, summarize
from . import ttanomaly
from .model import PhaseModels
from .knowledge import (PHASE_BY_N, CQA, export_json, phase_short_name,
                        TOTAL_TARGET_MIN, match_master_step, EQUIPMENT, MASTER_RECIPE_STEPS)
from . import calibration as calib

SG_RESOLUTION = 0.005     # the MES SPG record carries 2 decimals (real batch: 1.62) -> +/-0.005 measurement resolution
PH_RESOLUTION = 0.005
RECENT_NOTE = "50 batches within 3 days"

_DOC = {d["feature"]: d for d in FEATURE_DOC}


class Engine:
    def __init__(self, models_dir, calibration_rows=None):
        self.models_dir = pathlib.Path(models_dir)
        self.models = PhaseModels(self.models_dir / "cdc_models.joblib") if (self.models_dir / "cdc_models.joblib").exists() else None
        self.env = load_env(self.models_dir / "golden_envelope.json") if (self.models_dir / "golden_envelope.json").exists() else None
        self.metrics = json.loads((self.models_dir / "metrics.json").read_text()) if (self.models_dir / "metrics.json").exists() else None
        # baseline for the time / quality anomaly tables (scripts/build_tt_baseline.py); None = tables are not built
        self.tt_baseline = ttanomaly.load_baseline(self.models_dir / "tt_baseline.json")
        self.calibration_rows = calibration_rows or []     # real batches with actuals (from the history store)
        self.session_history = []                          # batches with results analysed earlier in the same upload (bulk ZIP / CLI)
        # measured results of the plant history the models were trained on (written by scripts/train.py)
        self.plant_results = _load_plant_results(self.models_dir / "plant_results.csv")
        # the batches the models were trained on never calibrate them (in-sample residuals)
        self.trained_ids = _load_trained_ids(self.models_dir / "training_feature_table.csv")
        calib.set_trained(self.trained_ids)

    def reload_models(self):
        self.__init__(self.models_dir, self.calibration_rows)

    def plant_history(self) -> list:
        """Measured results of previously analysed real batches, for the recent-history context features.
        Sources: the plant results shipped with the models (models/plant_results.csv), the history store (calibration
        rows carry batch_start, actual_ph, actual_sg) and the batches already analysed in the current bulk upload."""
        hist = [{"batch_id": r.get("batch_id"), "batch_start": r.get("batch_start"), "ph": r.get("actual_ph"), "sg": r.get("actual_sg")}
                for r in self.calibration_rows if r.get("batch_start")]
        # later sources win for the same batch: shipped plant results < history store < this upload
        return list(self.plant_results) + hist + list(self.session_history)

    # ------------------------------------------------------------------------------------------
    def analyze_upload(self, path_or_bytes, filename="upload.zip", actuals: dict | None = None, progress=None) -> dict:
        """progress: optional callback(event: dict) called at every stage."""
        t0 = time.time()
        emit = progress or (lambda e: None)
        # batches finished earlier in THIS upload are recent history for the later ones; everything older comes from the
        # history store (calibration rows) or the shipped plant results, which never include synthetic samples
        self.session_history = []
        try:
            sources = discover_batch_sources(path_or_bytes, filename)
        except Exception:
            sources = [{"name": filename, "filename": filename, "data": path_or_bytes, "type": "file"}]

        if len(sources) <= 1:
            src = sources[0] if sources else None
            data = src["data"] if src else path_or_bytes
            name = src["filename"] if src else filename
            return self._analyze_single_upload(data, name, actuals, progress, t0=t0)

        # Bulk sequential execution across multiple batch files
        emit({"stage": "bulk_start", "total_batches": len(sources), "message": f"Discovered {len(sources)} batch files in {filename}. Processing sequentially...", "t": time.time() - t0})
        out = {"ok": True, "filename": filename, "total_batches": len(sources), "validation": {"files": [], "issues": []}, "batches": {}, "batch_ids": [],
               "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "model_summary": self.models.summary if self.models else None, "data_mode": "bulk uploaded offline records"}
        for idx, src in enumerate(sources, 1):
            s_name = src["filename"]
            emit({"stage": "batch_start", "batch_idx": idx, "total_batches": len(sources), "filename": s_name,
                  "message": f"[{idx}/{len(sources)}] Analysing {s_name}...", "t": time.time() - t0})

            def sub_progress(e):
                ev = dict(e); ev["batch_idx"] = idx; ev["total_batches"] = len(sources); ev["current_file"] = s_name
                emit(ev)

            sub_res = self._analyze_single_upload(src["data"], s_name, actuals, sub_progress, t0=t0)
            if sub_res.get("ok"):
                for bid, b in sub_res.get("batches", {}).items():
                    out["batches"][bid] = b
                    out["batch_ids"].append(bid)
                    emit({"stage": "batch_done", "batch_idx": idx, "total_batches": len(sources), "batch_id": bid, "filename": s_name,
                          "pred_ph": (b.get("prediction", {}).get("ph") or {}).get("value"),
                          "pred_sg": (b.get("prediction", {}).get("sg") or {}).get("value"),
                          "anomalies": (b.get("anomaly_summary") or {}).get("n") or 0,
                          "current_phase": b.get("current_phase"),
                          "message": f"[{idx}/{len(sources)}] Completed Batch {bid} ({s_name})", "t": time.time() - t0})
                out["validation"]["files"].extend(sub_res.get("validation", {}).get("files", []))
                out["validation"]["issues"].extend(sub_res.get("validation", {}).get("issues", []))

        out["elapsed_s"] = round(time.time() - t0, 2)
        emit({"stage": "done", "total_batches": len(out["batch_ids"]), "message": f"bulk analysis of {len(out['batch_ids'])} batches complete in {out['elapsed_s']} s", "t": time.time() - t0})
        return out

    def _analyze_single_upload(self, path_or_bytes, filename="upload.zip", actuals: dict | None = None, progress=None, t0=None) -> dict:
        t0 = t0 or time.time()
        emit = progress or (lambda e: None)
        emit({"stage": "validate", "message": f"Reading and validating {filename}", "t": time.time() - t0})
        fn_low = str(filename).lower()
        if isinstance(path_or_bytes, (str, pathlib.Path)) and str(path_or_bytes).lower().endswith((".xlsx", ".csv", ".xlsm")):
            res = read_path(path_or_bytes)
        elif fn_low.endswith((".xlsx", ".csv", ".xlsm")):
            raw = path_or_bytes.read_bytes() if isinstance(path_or_bytes, pathlib.Path) else (bytes(path_or_bytes) if not hasattr(path_or_bytes, "read") else path_or_bytes.read())
            res = parse_file(raw, filename)
            validate(res)
        else:
            try:
                res = read_zip(path_or_bytes)
            except Exception as e:  # noqa
                emit({"stage": "error", "message": str(e), "t": time.time() - t0})
                return {"ok": False, "error": f"ZIP could not be read: {e}", "validation": {"files": [], "issues": []}}
        out = {"ok": True, "filename": filename, "validation": res.to_dict(), "batches": {}, "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
               "model_summary": self.models.summary if self.models else None, "data_mode": "uploaded historical/offline records (no live sensor feed)"}
        if res.records.empty:
            out["ok"] = False; out["error"] = "no batch records found"
            emit({"stage": "error", "message": "no batch records found", "t": time.time() - t0})
            return out
        ids = list(res.records.groupby("batch_id", sort=False).groups.keys())
        emit({"stage": "validated", "message": f"{len(res.records)} records in {len(ids)} batch(es)", "batch_ids": ids, "t": time.time() - t0})
        for bid, g in res.records.groupby("batch_id", sort=False):
            act = (actuals or {}).get(bid)
            b = self.analyze_batch(g, res.issues_for(bid), actual_override=act, progress=progress, t0=t0)
            try:    # time / quality anomaly tables; they must never break the prediction
                b["tt"] = ttanomaly.analyze((getattr(res, "raw", None) or {}).get(bid), self.tt_baseline)
            except Exception as e:   # noqa
                b["tt"] = None
                b.setdefault("data_quality", []).append({"severity": "warning", "code": "TT_TABLES", "message": f"The time / quality anomaly tables could not be built: {e}"})
            out["batches"][bid] = b
        out["batch_ids"] = list(out["batches"].keys())
        out["elapsed_s"] = round(time.time() - t0, 2)
        emit({"stage": "done", "message": f"analysis complete in {out['elapsed_s']} s", "t": time.time() - t0})
        return out

    # ------------------------------------------------------------------------------------------
    def analyze_batch(self, records: pd.DataFrame, issues: list, actual_override: dict | None = None, progress=None, t0=None) -> dict:
        t0 = t0 or time.time()
        emit = progress or (lambda e: None)
        bid = str(records["batch_id"].iloc[0])
        emit({"stage": "map", "batch_id": bid, "message": f"Batch {bid}: mapping {len(records)} records to the 14 phases", "t": time.time() - t0})
        mapped, notes = map_phases(records)
        status = batch_status(mapped)
        cal = calib.compute(self.calibration_rows, exclude_batch_id=bid)
        if status["current_phase"] is None:
            return {"batch_id": bid, "ok": False, "error": "no records could be mapped to a CDC phase", "map_notes": notes,
                    "status": status, "validation_issues": [i.to_dict() for i in issues]}
        cache = phase_feature_cache(mapped)
        labels = labels_from_records(mapped)
        batch_start = records["start_time"].min()
        context = recent_history_context(self.plant_history(), batch_start, exclude_batch_id=bid)
        actual = {"ph": labels["ph"], "sg": labels["sg"], "source": "MES PHC/SPG records" if not np.isnan(labels["ph"]) or not np.isnan(labels["sg"]) else None}
        if actual_override:
            for key in ("ph", "sg"):
                if actual_override.get(key) is not None:
                    actual[key] = float(actual_override[key]); actual["source"] = "entered by user"
        actual = {k: (None if isinstance(v, float) and np.isnan(v) else v) for k, v in actual.items()}
        present = [p["phase"] for p in status["phases"] if p["status"] in ("completed", "active")]
        current = status["current_phase"]
        # ---- phase-wise predictions (every phase that has data, in order) ----
        timeline = []
        emit({"stage": "batch", "batch_id": bid, "message": f"Batch {bid}: {len(present)} phases present, current phase {current}",
              "current_phase": current, "phases": present, "t": time.time() - t0})
        for k in present:
            tk = time.time()
            emit({"stage": "phase", "batch_id": bid, "phase": k, "name": PHASE_BY_N[k]["name"], "short": phase_short_name(k),
                  "message": f"Phase {k}: features, prediction, golden comparison, anomalies", "t": time.time() - t0})
            f = features_through_phase(mapped, k, cache, context)
            preds = {t: calib.apply(self._predict(f, k, t, with_drivers=(k == current),
                                                  model_inputs=self._model_inputs(t, k, f, mapped, cache, context)), cal, t)
                     for t in ("ph", "sg")}
            for t in ("ph", "sg"):
                preds[t]["spec"] = spec_status(preds[t].get("value"), t)
            cmp_ = compare(f, self.env, k) if self.env else []
            an = quality_anomalies(f, k, preds, actual if k == current else None) + time_anomalies(f, k, cmp_, status) + process_anomalies(f, k, cmp_)
            if k == current:
                an += data_quality_anomalies(issues, mapped, status, f, k)
            entry = {"phase": k, "name": PHASE_BY_N[k]["name"], "short": phase_short_name(k),
                     "status": next(p["status"] for p in status["phases"] if p["phase"] == k),
                     "pred_ph": preds["ph"], "pred_sg": preds["sg"], "anomaly_summary": summarize(an),
                     "n_inputs_missing": len(preds["ph"].get("missing_inputs", [])),
                     "physics": self._physics_summary(f, k)}
            if k == current:
                entry["anomalies"] = an; entry["golden"] = cmp_; entry["features"] = _clean(f)
            entry["compute_ms"] = round((time.time() - tk) * 1000, 1)
            emit({"stage": "phase_done", "batch_id": bid, "phase": k, "ms": entry["compute_ms"], "pred_ph": preds["ph"].get("value"),
                  "pred_sg": preds["sg"].get("value"), "anomalies": entry["anomaly_summary"]["n"], "t": time.time() - t0})
            timeline.append(entry)
        cur = next(e for e in timeline if e["phase"] == current)
        # operative phase durations (features.DURATION_DEF) replace the raw record spans in the status rail
        fcur = cur["features"]
        for p in status["phases"]:
            v = fcur.get(f"p{p['phase']}_duration_min")
            p["duration_min"] = v
            p["duration_basis"] = "operative duration (see features.DURATION_DEF)"
        # ---- actual vs predicted ----
        evaluation = None
        if actual.get("ph") is not None or actual.get("sg") is not None:
            evaluation = {}
            for t in ("ph", "sg"):
                if actual.get(t) is None:
                    continue
                reso = SG_RESOLUTION if t == "sg" else PH_RESOLUTION
                by_ph = []
                for e in timeline:
                    v = e[f"pred_{t}"].get("value")
                    if v is not None:
                        lo, hi = e[f"pred_{t}"]["lo"], e[f"pred_{t}"]["hi"]
                        err = round(v - actual[t], 4)
                        abs_err = round(abs(v - actual[t]), 4)
                        pct_err = round((abs_err / actual[t]) * 100.0, 2)
                        w90 = bool(lo - reso <= actual[t] <= hi + reso)
                        wres = bool(abs_err <= reso)
                        by_ph.append({
                            "phase": e["phase"],
                            "name": e["name"],
                            "pred": v,
                            "error": err,
                            "abs_error": abs_err,
                            "pct_error": pct_err,
                            "within_90": w90,
                            "within_resolution": wres,
                            "raw_pred": (e[f"pred_{t}"].get("raw") or {}).get("value", v),
                            "is_correct": bool(w90 or wres or (abs_err <= (0.15 if t == "ph" else 0.02)))
                        })

                # Compute aggregate metrics across phases
                errors = [r["error"] for r in by_ph]
                abs_errors = [r["abs_error"] for r in by_ph]
                mae = round(float(np.mean(abs_errors)), 4) if abs_errors else None
                rmse = round(float(np.sqrt(np.mean(np.square(errors)))), 4) if errors else None
                mape = round(float(np.mean([r["pct_error"] for r in by_ph])), 2) if by_ph else None
                final_item = by_ph[-1] if by_ph else None
                final_diff = final_item["error"] if final_item else None
                final_abs_diff = final_item["abs_error"] if final_item else None
                final_pct_diff = final_item["pct_error"] if final_item else None
                pct_w90 = round(sum(1 for r in by_ph if r["within_90"]) / max(len(by_ph), 1) * 100.0, 1)
                pct_wres = round(sum(1 for r in by_ph if r["within_resolution"]) / max(len(by_ph), 1) * 100.0, 1)

                # Domain engineering root causes for error / difference
                reasons = []
                if t == "ph":
                    sil_dev = fcur.get("p7_silicate_dev_kg")
                    if sil_dev is not None and not np.isnan(sil_dev):
                        shift = round(sil_dev * 0.082, 3)
                        reasons.append(f"Phase 7 Silicate Lever: Sodium silicate dosed at {fcur.get('p7_silicate_kg')} kg ({sil_dev:+.2f} kg deviation vs 52.0 kg nominal). Each 1 kg shift alters final pH by +0.082 units (expected chemical equilibrium shift: {shift:+.3f} pH).")
                    p1_sbc = fcur.get("p1_sbc_kg")
                    if p1_sbc is not None and (p1_sbc < 25.5 or p1_sbc > 26.5):
                        reasons.append(f"Phase 1 Bicarbonate Buffer: SBC charged at {p1_sbc:.2f} kg alters baseline carbonate buffer capacity against subsequent acidic actives.")
                    if final_abs_diff is not None and final_abs_diff <= 0.05:
                        reasons.append("Measurement Resolution: Error is within ±0.05 pH units, which corresponds to plant laboratory benchtop pH probe tolerance.")
                else:
                    rho_id = fcur.get("rho_ideal_proj")
                    if rho_id is not None and not np.isnan(rho_id):
                        reasons.append(f"Air-Free Ideal Density: Theoretical mass balance yields rho_ideal = {rho_id:.4f} g/cc. Measured SG reflects rho_ideal x (1 - eps_air).")
                    p14_vsp = fcur.get("p14_vsp_final_mmhg")
                    p14_hold = fcur.get("p14_hold_min")
                    if p14_hold is not None and p14_hold >= 10.0 and p14_vsp is not None and p14_vsp <= -700:
                        reasons.append(f"Phase 14 Deep Vacuum: Vacuum held at {p14_vsp:.0f} mmHg for {p14_hold:.1f} min. In complete batches, deep vacuum extracts entrained air down to ~0.5-0.7% vol, bringing SG close to target 1.620.")
                    p9_diff = fcur.get("p9_pcc_transfer_diff_kg")
                    if p9_diff is not None and not np.isnan(p9_diff) and abs(p9_diff) > 20:
                        reasons.append(f"Chalk Powder Transfer Holdup: Phase 9 PCC mixer transfer shows {p9_diff:+.1f} kg difference vs weigh tank, representing line holdup that influences paste compounding density.")
                    if final_abs_diff is not None and final_abs_diff <= 0.005:
                        reasons.append("Sensor Quantization: Error is within ±0.005 g/cc, matching the 2-decimal digital reporting quantization of MES SPG records (1.62).")

                evaluation[t] = {
                    "actual": actual[t],
                    "spec": spec_status(actual[t], t),
                    "resolution": reso,
                    "resolution_note": "MES SPG/PHC records carry 2 decimals; an error inside +/-resolution is not distinguishable from measurement rounding",
                    "metrics": {
                        "mae": mae,
                        "rmse": rmse,
                        "mape_pct": mape,
                        "final_diff": final_diff,
                        "final_abs_diff": final_abs_diff,
                        "final_pct_diff": final_pct_diff,
                        "pct_within_90": pct_w90,
                        "pct_within_resolution": pct_wres
                    },
                    "by_phase": by_ph,
                    "reasons": reasons
                }
        phase_timings, process_timings, timing_summary = _build_timings(mapped, status, fcur)
        result = {
            "batch_id": bid, "ok": True, "train": records["train"].dropna().iloc[0] if records["train"].notna().any() else None,
            "lot": records["lot"].dropna().iloc[0] if records["lot"].notna().any() else None,
            "status": status, "map_notes": notes, "current_phase": current, "current_phase_name": PHASE_BY_N[current]["name"],
            "progress_pct": status["progress_pct"], "progress_basis": status["progress_basis"],
            "prediction": {"ph": cur["pred_ph"], "sg": cur["pred_sg"],
                           "ph_spec": spec_status(cur["pred_ph"].get("value"), "ph"), "sg_spec": spec_status(cur["pred_sg"].get("value"), "sg")},
            "actual": actual, "evaluation": evaluation, "timeline": timeline, "anomalies": cur["anomalies"],
            "anomaly_summary": cur["anomaly_summary"], "golden": cur["golden"], "features": cur["features"],
            "physics": cur["physics"], "data_quality": [i.to_dict() for i in issues],
            "process_status": self._process_status(cur["anomaly_summary"], status),
            "reliability": self._reliability(cur, issues, status),
            "calibration": cal,
            "batch_start": None if pd.isna(batch_start) else batch_start.strftime("%Y-%m-%d %H:%M:%S"),
            "recent_history": {"n_batches_used": int(context.get("n_used", 0)), **_clean({f: context.get(f) for f in CONTEXT_FEATURES}),
                               "basis": f"measured final pH/SG of batches that started before this one (last {RECENT_NOTE})"},
            "phase_timings": phase_timings,
            "process_timings": process_timings,
            "timing_summary": timing_summary,
            "records": _records_for_ui(mapped),
            "compute_ms_total": round(sum(e.get("compute_ms", 0) for e in timeline), 1),
        }
        # a finished batch with a measured result becomes context for the batches that follow it in the same upload
        if status["complete"] and (actual.get("ph") is not None or actual.get("sg") is not None) and not pd.isna(batch_start):
            self.session_history.append({"batch_id": bid, "batch_start": batch_start, "ph": actual.get("ph"), "sg": actual.get("sg")})
        return result

    # ------------------------------------------------------------------------------------------
    def _model_inputs(self, target, k, f, mapped, cache, context):
        """Inputs for the phase-k model. When phase k keeps an earlier phase's model (training found it more accurate),
        that model gets the inputs of ITS phase: running totals such as the mass charged so far differ by phase."""
        j = (self.models.models.get((target, k)) or {}).get("from_phase") if self.models else None
        return f if not j or j == k else features_through_phase(mapped, j, cache, context)

    def _predict(self, f, k, target, with_drivers=True, model_inputs=None):
        if self.models is None:
            return {"value": None, "lo": None, "hi": None, "model": None, "note": "no trained model artifacts found - run scripts/train.py"}
        p = self.models.predict(model_inputs if model_inputs is not None else f, k, target, with_drivers=with_drivers)
        if p.get("value") is None:
            return p
        # physics cross-check
        if target == "ph":
            pp = ph_prior(f.get("p7_silicate_kg") if k >= 7 else None, f.get("p7_flush_kg") if k >= 7 else None)
            p["physics_prior"] = pp
        else:
            rho = f.get("rho_ideal_proj")
            eps_ref = (self.env or {}).get("eps_air_reference") or {}
            p["physics_prior"] = {"rho_ideal": None if rho is None or np.isnan(rho) else round(float(rho), 4),
                                  "eps_air_reference": eps_ref.get("median"),
                                  "sg_physics_only": None if rho is None or np.isnan(rho) or eps_ref.get("median") is None else round(float(rho * (1 - eps_ref["median"])), 4),
                                  "implied_eps_air": None if rho is None or np.isnan(rho) else round(float(entrained_air_from_sg(p["value"], rho)), 5),
                                  "basis": "SG = rho_ideal(actual masses so far, targets for the rest) x (1 - entrained air) [PDF 3.2]"}
        p["spec"] = spec_status(p["value"], target)
        p["drivers_note"] = "effect of resetting each input to its training median ('what-if' attribution of the fitted model)"
        return p

    def _physics_summary(self, f, k):
        rho = f.get("rho_ideal_proj")
        masses_known = [m for m in ("p1_sorbitol_kg", "p2_water_kg", "p7_silicate_kg", "p9_pcc_total_kg", "p12_rncc_kg", "p11_sls_kg") if f.get(m) is not None and not np.isnan(f.get(m, np.nan))]
        return {"rho_ideal_proj": None if rho is None or np.isnan(rho) else round(float(rho), 4),
                "rho_ideal_doc_range": CQA["sg"]["rho_ideal_range"], "ph_prior": f.get("ph_prior"),
                "cum_charged_kg": None if np.isnan(f.get("cum_charged_kg", np.nan)) else round(float(f["cum_charged_kg"]), 1),
                "vacuum_flag_count": f.get("vacuum_flag_count"), "mass_flag_count": f.get("mass_flag_count"),
                "silicate_locked": k >= 7 and f.get("p7_silicate_kg") is not None and not np.isnan(f.get("p7_silicate_kg", np.nan)),
                "masses_known": masses_known}

    @staticmethod
    def _process_status(summary, status):
        if status["complete"]:
            base = "Batch complete - QA release stage"
        else:
            base = f"Running - phase {status['current_phase']} active"
        return {"text": base, "level": summary["status"]}

    @staticmethod
    def _reliability(cur, issues, status):
        errs = [i for i in issues if i.severity == "error"]
        missing = cur["pred_ph"].get("missing_inputs", []) if cur["pred_ph"].get("value") is not None else []
        if errs or cur["pred_ph"].get("value") is None:
            level, why = "unreliable", "ingest errors or no model" if errs else cur["pred_ph"].get("note", "")
        elif len(missing) > 5:
            level, why = "degraded", f"{len(missing)} model inputs missing (imputed with training medians)"
        elif cur["anomaly_summary"]["by_severity"].get("critical", 0) and any(a["evidence"] == "data quality" for a in cur["anomalies"]):
            level, why = "degraded", "critical data-quality anomaly present"
        else:
            level, why = "ok", "all required inputs present"
        return {"level": level, "reason": why, "missing_inputs": missing}


def _build_timings(mapped: pd.DataFrame, status: dict, cur_features: dict) -> tuple[list[dict], list[dict], dict]:
    """
    Construct phase_timings (for all 14 compounding phases) and process_timings
    (step-by-step master recipe schedule matching actual batch records).
    """
    phase_timings = []
    for p in status["phases"]:
        k = p["phase"]
        p_info = PHASE_BY_N.get(k, {})
        dur_act = cur_features.get(f"p{k}_duration_min")
        if dur_act is None or (isinstance(dur_act, float) and np.isnan(dur_act)):
            dur_act = p.get("duration_min")
        target_min = float(p_info.get("dur_target", p.get("target_min", 0.0)))
        dur_band = p_info.get("dur_band")

        var_min = None
        pct_tgt = None
        if dur_act is not None and not (isinstance(dur_act, float) and np.isnan(dur_act)):
            var_min = round(float(dur_act - target_min), 2)
            pct_tgt = round(float((dur_act / target_min) * 100.0), 1) if target_min > 0 else 100.0

        t_stat = "pending"
        if p["status"] in ("completed", "active"):
            if dur_act is None or (isinstance(dur_act, float) and np.isnan(dur_act)):
                t_stat = "running" if p["status"] == "active" else "unknown"
            else:
                lo = dur_band[0] if dur_band and dur_band[0] is not None else target_min * 0.8
                hi = dur_band[1] if dur_band and dur_band[1] is not None else target_min * 1.2
                if dur_act < lo:
                    t_stat = "fast"
                elif dur_act > hi:
                    t_stat = "delayed"
                else:
                    t_stat = "on_time"
        elif p["status"] == "skipped":
            t_stat = "skipped"

        t_col = "green" if t_stat in ("on_time", "completed") else ("red" if t_stat == "delayed" else ("blue" if t_stat == "fast" else "gray"))

        phase_timings.append({
            "phase": k,
            "name": p["name"],
            "short": phase_short_name(k),
            "stage": p_info.get("stage", ""),
            "unit": p_info.get("unit", ""),
            "status": p["status"],
            "start_time": p.get("start"),
            "end_time": p.get("end"),
            "duration_min": round(float(dur_act), 2) if dur_act is not None and not (isinstance(dur_act, float) and np.isnan(dur_act)) else None,
            "target_min": target_min,
            "variance_min": var_min,
            "pct_of_target": pct_tgt,
            "dur_band": dur_band,
            "timing_status": t_stat,
            "timing_color": t_col,
        })

    # Step-by-step process timings from mapped records
    process_timings = []
    sorted_m = mapped.sort_values(["start_time", "step"], na_position="last")
    for idx, (_, r) in enumerate(sorted_m.iterrows()):
        step_no = int(r["step"]) if pd.notna(r.get("step")) else (idx + 1)
        ph = int(r["phase"]) if pd.notna(r.get("phase")) else None
        unit = str(r.get("equipment") or r.get("unit_code") or "")
        proc = str(r.get("procedure") or "")
        op = str(r.get("operation") or "")
        code = str(r.get("code") or "")
        desc_raw = str(r.get("description") or "")

        matched = match_master_step(proc, op, code, unit)

        st_dt = r.get("start_time")
        end_dt = r.get("end_time")
        st_str = st_dt.strftime("%Y-%m-%d %H:%M:%S") if pd.notna(st_dt) else None
        end_str = end_dt.strftime("%Y-%m-%d %H:%M:%S") if pd.notna(end_dt) else None

        dur_min = None
        if pd.notna(st_dt) and pd.notna(end_dt):
            diff_s = (end_dt - st_dt).total_seconds()
            dur_min = round(diff_s / 60.0, 2)
        elif pd.notna(r.get("duration_min")):
            dur_min = round(float(r["duration_min"]), 2)
        elif pd.notna(r.get("actual")) and 0 < r["actual"] <= 7200 and code == "TIM":
            dur_min = round(float(r["actual"]) / 60.0, 2)

        dur_sec = round(dur_min * 60.0, 1) if dur_min is not None else None

        tgt_min = matched["target_time_min"] if matched else None
        tgt_sec = matched["target_time_sec"] if matched else None
        var_min = round(dur_min - tgt_min, 2) if (dur_min is not None and tgt_min is not None) else None

        t_status = "on_time"
        if dur_min is None:
            t_status = "running" if st_str and not end_str else "pending"
        elif tgt_min is None or tgt_min == 0:
            t_status = "completed"
        else:
            tol = max(0.5, tgt_min * 0.25)
            if dur_min > tgt_min + tol:
                t_status = "delayed"
            elif dur_min < max(0.1, tgt_min - tol):
                t_status = "fast"
            else:
                t_status = "on_time"

        t_color = "green" if t_status in ("on_time", "completed") else ("red" if t_status == "delayed" else ("blue" if t_status == "fast" else "gray"))

        process_timings.append({
            "step": step_no,
            "phase": ph,
            "phase_name": PHASE_BY_N.get(ph, {}).get("name") if ph else None,
            "unit": unit,
            "unit_name": EQUIPMENT.get(unit, {}).get("name", unit),
            "procedure": proc,
            "operation": op,
            "code": code,
            "description": matched["desc"] if matched else (desc_raw or f"{proc} - {op}"),
            "category": matched["category"] if matched else (str(r.get("category")) if pd.notna(r.get("category")) else "Process Action"),
            "start_time": st_str,
            "end_time": end_str,
            "duration_min": dur_min,
            "duration_sec": dur_sec,
            "target_time_min": tgt_min,
            "target_time_sec": tgt_sec,
            "variance_min": var_min,
            "target_qty": r.get("target") if pd.notna(r.get("target")) else (matched.get("target_qty") if matched else None),
            "actual_qty": r.get("actual") if pd.notna(r.get("actual")) else None,
            "uom": r.get("uom") if pd.notna(r.get("uom")) else (matched.get("uom") if matched else ""),
            "timing_status": t_status,
            "timing_color": t_color,
            "is_side_prep": bool(r.get("is_side_prep", False)),
        })

    act_durations = [p["duration_min"] for p in phase_timings if p["duration_min"] is not None]
    total_act_min = round(float(sum(act_durations)), 1) if act_durations else None
    timing_summary = {
        "total_target_min": TOTAL_TARGET_MIN,
        "total_actual_min": total_act_min,
        "variance_min": round(float(total_act_min - TOTAL_TARGET_MIN), 1) if total_act_min is not None else None,
        "on_time_phases": sum(1 for p in phase_timings if p["timing_status"] == "on_time"),
        "delayed_phases": sum(1 for p in phase_timings if p["timing_status"] == "delayed"),
        "fast_phases": sum(1 for p in phase_timings if p["timing_status"] == "fast"),
        "total_steps": len(process_timings),
    }

    return phase_timings, process_timings, timing_summary


def _load_trained_ids(path) -> set:
    """models/training_feature_table.csv (written by scripts/train.py): the ids of the batches the models were trained on."""
    try:
        if not pathlib.Path(path).exists():
            return set()
        return set(pd.read_csv(path, usecols=["batch_id"], dtype={"batch_id": str})["batch_id"].dropna().unique())
    except Exception:   # noqa  - a damaged file must never stop the app; calibration then uses every batch
        return set()


def _load_plant_results(path) -> list:
    """models/plant_results.csv: batch_id, batch_start, train, ph, sg of every labelled batch in the training export."""
    try:
        if not pathlib.Path(path).exists():
            return []
        d = pd.read_csv(path, dtype={"batch_id": str})
        return [{"batch_id": r.batch_id, "batch_start": r.batch_start, "ph": None if pd.isna(r.ph) else float(r.ph),
                 "sg": None if pd.isna(r.sg) else float(r.sg)} for r in d.itertuples()]
    except Exception:   # noqa  - a damaged file must never stop the app; the model then imputes the history inputs
        return []


def _clean(f: dict) -> dict:
    return {k: (None if v is None or (isinstance(v, float) and np.isnan(v)) else round(float(v), 4)) for k, v in f.items()}


def _records_for_ui(m: pd.DataFrame) -> list:
    cols = ["step", "equipment", "unit_code", "procedure", "code", "start_time", "end_time", "duration_min", "target", "actual", "actual2", "uom", "phase", "is_side_prep"]
    d = m[cols].sort_values(["start_time", "step"], na_position="last").copy()
    for c in ("start_time", "end_time"):
        d[c] = d[c].map(lambda v: None if pd.isna(v) else v.strftime("%Y-%m-%d %H:%M:%S"))
    d = d.astype(object).where(d.notna(), None)
    return d.to_dict(orient="records")


def knowledge_payload(engine: Engine) -> dict:
    kb = export_json()
    kb["feature_doc"] = FEATURE_DOC
    kb["metrics"] = engine.metrics
    kb["golden_envelope"] = engine.env
    return kb


def to_json(obj) -> str:
    return json.dumps(obj, default=_default, allow_nan=False)


def _default(o):
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    if isinstance(o, float) and np.isnan(o):
        return None
    return str(o)

"""
Real-time anomaly detection for a running CDC batch.

Three categories (quality / time / process) and three evidence levels:
  'documented rule'  - a limit or interlock written in the source documents (knowledge.py / features.FEATURE_DOC)
  'statistical'      - unusual relative to the Golden Batch envelope (NOT a confirmed fault)
  'data quality'     - missing, invalid, duplicate or substituted data that weakens the prediction
Every anomaly carries: category, phase, variable, observed, expected, severity (info|warning|critical), evidence,
reason, recommendation, source.
"""
from __future__ import annotations
import numpy as np
from .knowledge import CQA, PHASE_BY_N, GLOBAL_INTERLOCKS, TOTAL_TARGET_MIN
from .features import FEATURE_DOC

_DOC = {d["feature"]: d for d in FEATURE_DOC}
# derived duplicates of another feature (already covered by the primary feature's rule)
GENERIC_SKIP = {"p7_silicate_dev_kg", "p11_temp_margin_c", "p13_temp_margin_c", "p4_gate_time_min", "p9_pcc_mixer_kg", "p12_rncc_mixer_kg"}


def _v(f, k):
    v = f.get(k)
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)


def _a(cat, phase, var, obs, exp, sev, evidence, reason, rec="", src=""):
    return dict(category=cat, phase=phase, variable=var, observed=obs, expected=exp, severity=sev, evidence=evidence,
                reason=reason, recommendation=rec, source=src)


# ------------------------------------------------------------------------------------------------
def process_anomalies(f: dict, k: int, comparison: list) -> list:
    """Documented-constraint checks + statistical envelope deviations for all phases <= k."""
    out = []
    # ---- documented interlocks / constraints (phase-specific) ----
    rules = [
        # (phase, feature, predicate, severity, reason, recommendation, source)
        (1, "p1_dissolution_s", lambda v: v < 720, "warning", "SBC mixing timer below 12 min (80 % of 15 min target)",
         "Verify SBC dissolution visually before transfer to T-133", "[PFD] P1 interlock / [CRIT] P1 rule 1"),
        (1, "p1_sorbitol_kg", lambda v: v < 1094.0 or v > 1105.7, "warning", "Sorbitol charge outside the wide capability band 1094.0-1105.7 kg",
         "High risk of downstream mass-balance / SG deviation - check flow meter FV-13101", "[CRIT] P1 rule 2"),
        (3, "p5_hopper_dwell_min", lambda v: v > 15, "warning", "Gum hopper dwell above 15 min (moisture pickup, fish-eye risk)",
         "Verify gum free-flow before eductor induction", "[PFD] P3 / [CRIT] P3 rule 1"),
        (4, "p4_preheat_gate_c", lambda v: v < 52.0, "critical", "Batch temperature below the 52.0C G1 interlock at gum induction",
         "Hydration efficiency collapses below 52C - do not bypass WAH", "[PFD] P4 G1 / [CRIT] G1"),
        (5, "p5_wav_actual_mmhg", lambda v: v > -400, "critical", "Kettle vacuum weaker than -400 mmHg at the eductor gate",
         "Disperser must be limited to 70 %; expect surface dusting / micro-foam entrainment", "[PFD] P5 interlock / [CRIT] P5 rule 1"),
        (5, "p5_vac_actual_mmhg", lambda v: v < -450, "warning", "Kettle vacuum deeper than -450 mmHg (flash-boil risk of hot slurry)",
         "Check PCV-13301 modulation", "[PFD] P5"),
        (5, "p5_agd_run_min", lambda v: v > 47, "warning", "Disperser run time above 47 min",
         "Extended-shear risk: possible thermal/viscosity overshoot before the cook", "[CRIT] P5 rule 2"),
        (5, "p5_agd_run_min", lambda v: v < 34, "warning", "Disperser run time below 34 min (2,040 s)",
         "Under-shearing leaves un-hydrated fish-eyes", "[PFD] P5"),
        (6, "p6_cook_gate_c", lambda v: v < 60.0, "critical", "Cook gate temperature below 60.0C",
         "Cook timer must not count below 60C; incomplete hydration -> low viscosity / delayed pH drift", "[PFD] P6 / [CRIT] P6 rule 1"),
        (6, "p6_cook_gate_c", lambda v: v > 65.0, "warning", "Cook temperature above 65C",
         "Xanthan thermal depolymerisation risk", "[CRIT] P6"),
        (6, "p6_cook_hold_min", lambda v: v < 18, "critical", "Cook hold shorter than 18 min (1,080 s)",
         "Short cooks cause delayed hydration; hold must be 1,200 s", "[PFD] P6 / [CRIT] P6"),
        (6, "p6_cook_hold_min", lambda v: v > 25, "warning", "Cook hold longer than 25 min",
         "Diminishing hydration return vs. rising thermal-degradation risk", "[CRIT] P6"),
        (6, "p6_disperser_during_cook_pct", lambda v: v > 0, "critical", "Disperser not at 0 % during the cook",
         "High shear at 62C tears hydrated polymer chains", "[PFD] P6"),
        (7, "p7_silicate_kg", lambda v: v < 50.6 or v > 53.4, "critical", "Sodium silicate delivery outside 50.6-53.4 kg",
         "Critical Quality Alarm: hold batch, QA sign-off required before gel transfer (+0.082 pH per kg)", "[PFD] P7 interlock / [CRIT] P7 rule 1"),
        (7, "p7_flush_kg", lambda v: v < 24.4, "warning", "Purified-water flush below 24.4 kg",
         "Silicate may remain in the delivery line -> low-pH batch", "[PFD] P7"),
        (7, "p7_agd_pct", lambda v: v < 100, "warning", "Disperser below 100 % during silicate incorporation",
         "Localised high-pH streak risk; recommend extended hold before transfer", "[CRIT] P7 rule 2"),
        (7, "p7_gel_mass_est_kg", lambda v: v < 2335 or v > 2354, "warning", "Gel mass by input sum outside 2,335-2,354 kg", "Check load cells / transfers", "[PFD] P7"),
        (8, "p8_wav_actual_mmhg", lambda v: v > -550, "critical", "Mixer vacuum did not reach -550 mmHg before gel transfer (G2)",
         "Do not proceed to powder phases 9-13 until re-pulled and confirmed", "[PFD] P8 G2 / [CRIT] G2"),
        (8, "p8_vac_actual_mmhg", lambda v: v < -650, "warning", "Main vacuum deeper than -650 mmHg while gel enters hot",
         "Flash-boil risk: monitor vapour-phase bubble re-entrainment", "[CRIT] P8 rule 2"),
        (8, "p8_gel_heel_kg", lambda v: v > 40, "warning", "Gel line hold-up above 40 kg", "Transfer line heel / load-cell tare check", "[PDF] 4.2 bottleneck 3"),
        (9, "p9_wav_weakest_mmhg", lambda v: v > -520, "warning", "Vacuum weaker than -520 mmHg at a powder gate",
         "Rotary valve shuts automatically; extend post-induction hold +1 min per split", "[PFD] P9 / [CRIT] P9 rule 1"),
        (9, "p9_pcc_split_imbalance_kg", lambda v: v > 54.6, "warning", "PCC split-to-split variance above +/-10 % of 546 kg",
         "Verify eductor / valve metering calibration", "[CRIT] P9 rule 2"),
        (9, "p9_pcc_total_kg", lambda v: v < 1079 or v > 1105, "warning", "Total PCC outside 1,079-1,105 kg", "Primary density driver - carry Mass Balance Flag (G4)", "[PFD] P9"),
        (10, "p10_queue_delay_min", lambda v: v > 15, "info", "TiO2 step delayed > 15 min",
         "Scheduling / queue delay - not a process-safety event", "[CRIT] P10 rule 1"),
        (11, "p11_wac_temp_c", lambda v: v > 52.0, "critical", "Batch above 52.0C at SLS dosing (G3)",
         "SLS added hot permanently entraps air; valve XV-15303 must stay closed", "[PFD] P11 G3 / [CRIT] G3"),
        (11, "p11_wav_mmhg", lambda v: v > -515, "critical", "Vacuum weaker than -515 mmHg during SLS induction",
         "Foam stabilisation likely - extend the Phase-14 de-aeration hold by +2 min", "[CRIT] P11 rule 2"),
        (11, "p11_sls_kg", lambda v: v < 390.1 or v > 391.4, "warning", "SLS mass outside 390.1-391.4 kg", "Tight +/-0.3 % tolerance (foam / SG)", "[PFD] P11"),
        (12, "p12_rncc_kg", lambda v: v > 1234.4, "critical", "RNCC charge above 1,234.4 kg",
         "High mass-balance alarm; QA hold before flavour", "[PFD] P12 interlock / [CRIT] P12 rule 1"),
        (12, "p12_rncc_kg", lambda v: v < 1209.6, "warning", "RNCC charge below 1,209.6 kg", "Carry Mass Balance Flag (G4)", "[PFD] P12"),
        (13, "p13_wac_temp_c", lambda v: v > 46.0, "critical", "Batch above 46.0C at flavour dosing (G3)",
         "Menthol / terpenes flash off under vacuum; valve XV-15305 must stay closed", "[PFD] P13 G3 / [CRIT] G3"),
        (13, "p13_wac_temp_c", lambda v: 44.0 < v <= 46.0, "info", "Flavour gate cleared with < 2C margin",
         "Recommended early warning at 44C", "[CRIT] P13 rule 1"),
        (13, "p13_wav_mmhg", lambda v: v < -530, "warning", "Vacuum deeper than -530 mmHg during flavour induction",
         "Volatile stripping risk - log for sensory QA correlation", "[PFD] P13 interlock / [CRIT] P13 rule 2"),
        (13, "p13_benzyl_kg", lambda v: v < 15.1, "critical", "Benzyl alcohol below 15.1 kg", "Preservative under-dose is a microbiological hold", "[CRIT] P13"),
        (14, "p14_wav_actual_mmhg", lambda v: v > -695.0, "critical", "Vacuum did not cross -695 mmHg",
         "The 600 s timer must not start; restore vacuum", "[PFD] P14 / [CRIT] P14 rule 1"),
        (14, "p14_hold_min", lambda v: v < 10.0, "critical", "De-aeration hold shorter than 10 min",
         "Directly results in under-dense paste - never shorten", "[PDF] checklist 5 / [CRIT] P14"),
        (14, "p14_vsp_final_mmhg", lambda v: v > -700, "warning", "Deep-vacuum setpoint weaker than -700 mmHg", "Insufficient Stokes-law bubble extraction within 10 min", "[CRIT] P14"),
        (14, "p14_drop_kg", lambda v: v < 5180 or v > 5220, "warning", "Drop-tank discharge outside 5,180-5,220 kg", "Yield / heel check", "[PFD] P14"),
    ]
    for phase, feat, pred, sev, reason, rec, src in rules:
        if phase > k:
            continue
        v = _v(f, feat)
        if v is not None and pred(v):
            d = _DOC[feat]
            out.append(_a("process", phase, feat, round(v, 3), d["band"], sev, "documented rule", reason, rec, src))
    # ---- generic documented-band checks for features not covered above ----
    covered = {r[1] for r in rules}
    for name, d in _DOC.items():
        if name in covered or name in GENERIC_SKIP or not d["band"] or d["phase"] > k or d["phase"] == 0 or name.endswith("_duration_min"):
            continue
        v = _v(f, name)
        if v is None:
            continue
        lo, hi = d["band"]
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            direction = "below" if (lo is not None and v < lo) else "above"
            width = (hi - lo) if (lo is not None and hi is not None) else None
            exceed = (lo - v) if direction == "below" else (v - hi)
            sev = "warning" if (width is None or exceed > 0.5 * width) else "info"
            out.append(_a("process", d["phase"], name, round(v, 3), d["band"], sev, "documented rule",
                          f"{d['description']} {direction} the documented band {d['band']}", "Investigate against the phase KPP table", d["source"]))
    # ---- statistical deviations from the golden envelope (not covered by a documented breach) ----
    flagged = {a["variable"] for a in out}
    for c in comparison:
        if (c["feature"] in flagged or c["z"] is None or c["feature"].endswith("_duration_min") or c["phase"] > k
                or _DOC[c["feature"]]["phase"] == 0 or c["feature"] in GENERIC_SKIP):
            continue
        if c["stat_severity"] in ("unusual", "outlier"):
            sev = "warning" if c["stat_severity"] == "outlier" else "info"
            out.append(_a("process", c["phase"], c["feature"], round(c["value"], 3),
                          f"median {c['median']:.3g} (P05-P95 {c['p05']:.3g} to {c['p95']:.3g})", sev, "statistical",
                          f"{c['description']}: robust z = {c['z']:+.1f} vs. Golden envelope ({c['pct_status']}) - statistically unusual, not a confirmed fault",
                          "Review trend; confirm with instrument reading", "Golden envelope"))
    return out


def time_anomalies(f: dict, k: int, comparison: list, status: dict) -> list:
    out = []
    cmp_by = {c["feature"]: c for c in comparison}
    active = {p["phase"] for p in status.get("phases", []) if p["status"] == "active"}
    for n in range(1, k + 1):
        feat = f"p{n}_duration_min"
        v = _v(f, feat)
        if v is None:
            continue
        d = _DOC[feat]; band = d["band"]; c = cmp_by.get(feat)
        exp = f"target {PHASE_BY_N[n]['dur_target']} min" + (f", documented band {band}" if band else "")
        if n in active:
            # phase still running: only an exceedance of the upper band is meaningful so far
            if band and band[1] is not None and v > band[1]:
                out.append(_a("time", n, feat, round(v, 1), exp, "warning", "documented rule",
                              f"Phase {n} has already run {v:.1f} min, longer than the documented band (still active)",
                              "Check the phase's interlock waits (heat/vacuum/cool) and utility supply", d["source"]))
            continue
        if band and ((band[0] is not None and v < band[0]) or (band[1] is not None and v > band[1])):
            over = band[1] is not None and v > band[1]
            sev = "critical" if (over and v > band[1] * 1.5) else "warning"
            out.append(_a("time", n, feat, round(v, 1), exp, sev, "documented rule",
                          f"{d['description']} = {v:.1f} min, {'longer' if over else 'shorter'} than the documented band",
                          "Check the phase's interlock waits (heat/vacuum/cool) and utility supply", d["source"]))
        elif c and c["z"] is not None and abs(c["z"]) >= 2:
            out.append(_a("time", n, feat, round(v, 1), f"median {c['median']:.1f} min (P05-P95 {c['p05']:.1f}-{c['p95']:.1f})",
                          "warning" if abs(c["z"]) >= 3 else "info", "statistical",
                          f"Phase {n} operative duration robust z = {c['z']:+.1f} vs. historical batches (statistically unusual)",
                          "Compare with recent batches on the same train", "Golden envelope"))
    # specific documented timing rules
    specific = [
        (4, "p4_gate_time_min", lambda v: v > 46, "warning", "Heating to the 52.5C gate took > 46 min", "Heating-rate deviation: check steam trap / jacket fouling / steam pressure 1.5-2.0 bar", "[CRIT] P4 rule 2"),
        (4, "p4_heating_run_min", lambda v: v > 40, "info", "Steam ramp run time above ~40 min (ideal 26.9 min)", "Gel kettle heating lag is the #2 historical anomaly hotspot", "[CRIT] Anomaly Score"),
        (10, "p10_queue_delay_min", lambda v: v > 15, "info", "Queue delay before TiO2 > 15 min", "Scheduling KPI, not a quality limit", "[CRIT] P10 rule 1"),
        (11, "p11_cooling_wait_min", lambda v: v > 10, "warning", "Waited > 10 min for the batch to cool to 52C", "Jacket cooling lag (documented bottleneck 1); consider dropping homogenizer to 0-20 % during pure cooling", "[PDF] 4.2"),
        (13, "p13_cooling_wait_min", lambda v: v > 10, "warning", "Waited > 10 min for the batch to cool to 46C", "Jacket cooling lag (documented bottleneck 1)", "[PDF] 4.2"),
        (8, "p8_wav_time_min", lambda v: v > 5, "warning", "Mixer took > 5 min to reach the -550 mmHg transfer gate", "Vacuum skid VP-201 / seal integrity check", "[PBD] 1.5 min target"),
        (8, "p8_transfer_min", lambda v: v > 12, "warning", "Gel transfer took > 12 min (target 5)", "Transfer line restriction / viscosity", "[PBD]"),
    ]
    for phase, feat, pred, sev, reason, rec, src in specific:
        if phase > k:
            continue
        v = _v(f, feat)
        if v is not None and pred(v):
            out.append(_a("time", phase, feat, round(v, 1), _DOC[feat]["band"], sev, "documented rule", reason, rec, src))
    el = _v(f, "elapsed_min")
    if el is not None and el > 210 and k >= 14:
        out.append(_a("time", 14, "elapsed_min", round(el, 1), "<= ~210 min (3.5 h)", "warning", "documented rule",
                      "Total batch cycle time above ~3.5 h (G5)", "Review Gel Cooking (P6) and Na-Silicate hold (P7) durations first", "[CRIT] G5"))
    return out


def quality_anomalies(f: dict, k: int, pred: dict, actual: dict | None = None) -> list:
    """pred: {'ph': {'value','lo','hi',...}, 'sg': {...}}; actual: {'ph': x, 'sg': y} if measured."""
    out = []
    for key, label in (("ph", "Final pH"), ("sg", "Final specific gravity")):
        p = pred.get(key) or {}
        v = p.get("value")
        spec = CQA[key]["release_spec"]
        lo, hi = spec
        if key == "sg":
            lo = max(lo, CQA["sg"]["qa_spec"][0]); hi = min(hi, CQA["sg"]["qa_spec"][1])
        if v is not None:
            if v < lo or v > hi:
                out.append(_a("quality", k, f"predicted_{key}", round(v, 3), [lo, hi], "critical", "model prediction",
                              f"{label} predicted outside the acceptable range at phase {k}",
                              "Investigate the ranked drivers; pH levers are P1/P2/P7 masses, SG levers are vacuum/temperature gates and the P14 hold", "[PDF] 3 / [PFD] P14"))
            else:
                margin = min(v - lo, hi - v)
                near = 0.15 if key == "ph" else 0.008
                if margin < near:
                    out.append(_a("quality", k, f"predicted_{key}", round(v, 3), [lo, hi], "warning", "model prediction",
                                  f"{label} predicted within {margin:.3f} of a specification limit", "Watch the remaining phases' gates closely", ""))
                if p.get("lo") is not None and (p["lo"] < lo or p["hi"] > hi):
                    out.append(_a("quality", k, f"predicted_{key}_interval", [round(p["lo"], 3), round(p["hi"], 3)], [lo, hi], "warning",
                                  "model prediction", f"{label} uncertainty interval overlaps a specification limit", "Prediction not yet conclusive", ""))
    # documented quality-related trends available at this stage
    sil = _v(f, "p7_silicate_kg")
    if sil is not None and k >= 7 and (sil < 50.6 or sil > 53.4):
        out.append(_a("quality", 7, "p7_silicate_kg", round(sil, 2), [50.6, 53.4], "critical", "documented rule",
                      f"Silicate {sil:.2f} kg shifts final pH by {0.082 * (sil - 52):+.2f} (0.082 pH/kg)", "QA hold before transfer", "[PFD] P7"))
    if k >= 6:
        cg, ch = _v(f, "p6_cook_gate_c"), _v(f, "p6_cook_hold_min")
        if (cg is not None and cg < 60) or (ch is not None and ch < 18):
            out.append(_a("quality", 6, "p6_cook", {"gate_c": cg, "hold_min": ch}, "gate >= 60C and hold >= 18 min", "warning", "documented rule",
                          "Incomplete polymer hydration is the documented leading hypothesis for post-release pH drift", "Root-cause the heating profile", "[CRIT] P6"))
    if k >= 11:
        t = _v(f, "p11_wac_temp_c"); vac = _v(f, "p11_wav_mmhg")
        if (t is not None and t > 52) or (vac is not None and vac > -515):
            out.append(_a("quality", 11, "p11_sls_conditions", {"temp_c": t, "vac_mmhg": vac}, "<= 52C and <= -515 mmHg", "critical", "documented rule",
                          "SLS dosed hot / under weak vacuum stabilises entrained air -> low final SG", "Extend Phase-14 hold to 12 min (composite rule)", "[CRIT] P11, P14 rule 2"))
    if k >= 14:
        h = _v(f, "p14_hold_min"); w = _v(f, "p14_wav_actual_mmhg")
        if (h is not None and h < 10) or (w is not None and w > -695):
            out.append(_a("quality", 14, "p14_deaeration", {"hold_min": h, "gate_mmhg": w}, ">= 10 min at <= -695 mmHg", "critical", "documented rule",
                          "De-aeration incomplete: under-dense paste expected", "Do not release on the timer alone; re-hold", "[PDF] checklist 5"))
    mf = _v(f, "mass_flag_count")
    if mf and mf >= 1:
        out.append(_a("quality", k, "mass_flag_count", int(mf), "0", "info", "documented rule",
                      f"{int(mf)} charge(s) outside their capability band - Mass Balance Flag carried to the Phase-14 release decision (G4)",
                      "Review the flagged charges before CNF", "[CRIT] G4"))
    if actual:
        for key, label in (("ph", "Measured final pH"), ("sg", "Measured final SG")):
            av = actual.get(key)
            if av is None or (isinstance(av, float) and np.isnan(av)):
                continue
            lo, hi = CQA[key]["release_spec"]
            if key == "sg":
                lo = max(lo, CQA["sg"]["qa_spec"][0]); hi = min(hi, CQA["sg"]["qa_spec"][1])
            if av < lo or av > hi:
                out.append(_a("quality", 14, f"actual_{key}", av, [lo, hi], "critical", "measurement",
                              f"{label} {av} is outside the release range", "InBatch blocks CNF - batch cannot be discharged", "[PFD] P14 interlock"))
    return out


def data_quality_anomalies(ingest_issues: list, mapped, status: dict, f: dict, k: int) -> list:
    out = []
    sev_map = {"error": "critical", "warning": "warning", "info": "info"}
    for i in ingest_issues:
        if i.code in ("RECORDS", "NON_CHRONOLOGICAL_STEPS", "UNMAPPED_COLUMNS"):
            continue
        out.append(_a("process", None, i.code, i.count, "", sev_map[i.severity], "data quality", i.message,
                      "Fix the export before trusting the prediction" if i.severity == "error" else "", "ingest validation"))
    # expected records that are missing in completed phases
    expectations = {1: ["p1_sorbitol_kg", "p1_sbc_kg"], 2: ["p2_water_kg", "p2_arginine_kg", "p2_smfp_kg"], 3: ["p3_cmc_kg", "p3_xanthan_kg"],
                    4: ["p4_slurry_in_kg", "p4_preheat_gate_c"], 5: ["p5_wav_actual_mmhg", "p5_gum_kg", "p5_slurry_kg"],
                    6: ["p6_cook_gate_c", "p6_cook_hold_min"], 7: ["p7_silicate_kg", "p7_flush_kg"], 8: ["p8_wav_actual_mmhg", "p8_gel_kg"],
                    9: ["p9_silica_kg", "p9_pcc_total_kg"], 10: ["p10_tio2_kg"], 11: ["p11_wac_temp_c", "p11_sls_kg", "p11_wav_mmhg"],
                    12: ["p12_rncc_kg"], 13: ["p13_wac_temp_c", "p13_premix_kg"], 14: ["p14_wav_actual_mmhg", "p14_hold_min"]}
    completed = {p["phase"] for p in status.get("phases", []) if p["status"] == "completed"}
    for n, feats in expectations.items():
        if n > k:
            continue
        for feat in feats:
            if _v(f, feat) is None:
                sev = "warning" if n in completed else "info"
                out.append(_a("process", n, feat, None, "value expected", sev, "data quality",
                              f"'{_DOC[feat]['description']}' is missing for {'completed' if n in completed else 'active'} phase {n}",
                              "Prediction uses the training median for this input - treat with caution", "feature extraction"))
    if mapped is not None and "map_note" in mapped and mapped["map_note"].notna().any():
        out.append(_a("process", None, "unmapped_records", int(mapped["map_note"].notna().sum()), "0", "warning", "data quality",
                      "Records that could not be assigned to a phase were excluded", "Check unit codes / material names", "phase mapping"))
    if status.get("missing_phases"):
        out.append(_a("process", None, "missing_phases", status["missing_phases"], "none", "warning", "data quality",
                      f"No records for phases {status['missing_phases']} although later phases exist", "Export may be incomplete", "phase mapping"))
    return out


def summarize(anomalies: list) -> dict:
    s = {"critical": 0, "warning": 0, "info": 0}
    by_cat = {"quality": 0, "time": 0, "process": 0}
    for a in anomalies:
        s[a["severity"]] = s.get(a["severity"], 0) + 1
        by_cat[a["category"]] = by_cat.get(a["category"], 0) + 1
    status = "critical" if s["critical"] else ("warning" if s["warning"] else "normal")
    return {"status": status, "by_severity": s, "by_category": by_cat, "n": len(anomalies)}

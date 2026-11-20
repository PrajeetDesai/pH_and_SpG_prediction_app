"""
Phase-wise, leakage-safe feature engineering.

features_through_phase(records, k) uses ONLY records assigned to phases <= k (main line and the side-preparation
records of materials consumed at or before phase k).  Final pH / SG checks (PHC / SPG) are never features.

Every feature is documented in FEATURE_DOC (name, phase, unit, meaning, source of the documented limit if any).
Operative phase durations are defined per phase (see DURATION_DEF) so that time anomalies compare like with like.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

from .knowledge import MATERIAL_BY_KEY, TRANSFERS, PHASE_BY_N, CQA
from .physics import rho_ideal_from_masses, ph_prior
from .phase_mapping import records_through_phase

# (phase, feature, unit, description, documented band or None, source)
FEATURE_DOC = []


def _doc(phase, name, unit, desc, band=None, src=""):
    FEATURE_DOC.append(dict(phase=phase, feature=name, unit=unit, description=desc, band=band, source=src))
    return name


# ---- documented bands pulled into feature docs -----------------------------------------------
F = {}
F["p1_sorbitol_kg"] = _doc(1, "p1_sorbitol_kg", "kg", "Sorbitol 70% charged to T-131", (1098.8, 1100.9), "[PFD] P1")
F["p1_sbc_kg"] = _doc(1, "p1_sbc_kg", "kg", "Sodium bicarbonate charged (2 bags)", (22.3, 29.7), "[PFD] P1")
F["p1_dissolution_s"] = _doc(1, "p1_dissolution_s", "s", "SBC dissolution timer actual", (850, 950), "[PFD] P1")
F["p1_dissolution_dev_s"] = _doc(1, "p1_dissolution_dev_s", "s", "SBC dissolution timer deviation vs 900s target", (-50, 50), "[PFD] P1")
F["p1_duration_min"] = _doc(1, "p1_duration_min", "min", "Operative duration: STR start -> dissolution TIM end", (20, 35), "[CRIT] P1")
F["p2_water_kg"] = _doc(2, "p2_water_kg", "kg", "Hot purified water charged", (485.1, 487.8), "[PFD] P2")
F["p2_kno3_kg"] = _doc(2, "p2_kno3_kg", "kg", "KNO3 charged", (25.5, 26.5), "[PFD] P2")
F["p2_smfp_kg"] = _doc(2, "p2_smfp_kg", "kg", "SMFP charged", (39.2, 39.8), "[PFD] P2")
F["p2_saccharin_kg"] = _doc(2, "p2_saccharin_kg", "kg", "Sodium saccharin charged", (13.9, 14.2), "[PFD] P2")
F["p2_sorbitol2_kg"] = _doc(2, "p2_sorbitol2_kg", "kg", "2nd sorbitol charge", (458.0, 462.0), "[PFD] P2")
F["p2_arginine_kg"] = _doc(2, "p2_arginine_kg", "kg", "L-arginine charged (6 bags)", (77.5, 78.5), "[PFD] P2")
F["p2_dissolution_total_s"] = _doc(2, "p2_dissolution_total_s", "s", "Sum of dissolution timers (300+300+600)", (1200, None), "[PFD] P2")
F["p2_dissolution_dev_s"] = _doc(2, "p2_dissolution_dev_s", "s", "Sum of dissolution timers deviation vs 1200s target", (0, None), "[PFD] P2")
F["p2_duration_min"] = _doc(2, "p2_duration_min", "min", "Operative duration: STR start -> last TIM end", (32, 48), "[CRIT] P2")
F["p3_cmc_kg"] = _doc(3, "p3_cmc_kg", "kg", "Na-CMC charged", (25.8, 26.2), "[PFD] P3")
F["p3_xanthan_kg"] = _doc(3, "p3_xanthan_kg", "kg", "Xanthan charged", (10.2, 10.55), "[PFD] P3")
F["p3_gum_total_kg"] = _doc(3, "p3_gum_total_kg", "kg", "Total gum mass staged", (36.0, 36.75), "[PFD] P3")
F["p3_duration_min"] = _doc(3, "p3_duration_min", "min", "Operative duration: STR -> last bag", (2, 6), "[CRIT] P3")
F["p4_slurry_in_kg"] = _doc(4, "p4_slurry_in_kg", "kg", "Sorbitol/SBC slurry received in T-133", (1120.0, 1132.0), "[PFD] P4")
F["p4_preheat_gate_c"] = _doc(4, "p4_preheat_gate_c", "C", "Temperature at WAH 52.5 gate clearance", (52.0, 55.0), "[PFD] P4")
F["p4_heating_peak_c"] = _doc(4, "p4_heating_peak_c", "C", "HEA record actual (temperature reached by the steam ramp)", None, "MES")
F["p4_heating_run_min"] = _doc(4, "p4_heating_run_min", "min", "HEA record run time (steam ramp)", None, "[CRIT] P4 ideal 26.9, statistical")
F["p4_gate_time_min"] = _doc(4, "p4_gate_time_min", "min", "Slurry transfer start -> 52.5C gate cleared", (None, 46), "[CRIT] P4 rule 2 (>46 min flag)")
F["p4_duration_min"] = _doc(4, "p4_duration_min", "min", "Operative duration: STR -> 52.5C gate cleared (ramp-from-cold target 38 min)", (None, 46), "[CRIT] P4 (upper bound only)")
F["p5_vac_actual_mmhg"] = _doc(5, "p5_vac_actual_mmhg", "mmHg", "Kettle vacuum VAC record actual", (-450, -400), "[PFD] P5")
F["p5_wav_actual_mmhg"] = _doc(5, "p5_wav_actual_mmhg", "mmHg", "Vacuum at WAV gate (eductor permissive)", (-450, -400), "[PFD] P5")
F["p5_gum_kg"] = _doc(5, "p5_gum_kg", "kg", "Gums inducted through eductor", (34.6, 38.2), "[PFD] P5")
F["p5_slurry_kg"] = _doc(5, "p5_slurry_kg", "kg", "Hot active slurry transferred from T-135", (1100.0, 1109.0), "[PFD] P5")
F["p5_agd_run_min"] = _doc(5, "p5_agd_run_min", "min", "High-shear disperser run time", (34, 50), "[PFD] P5 (2040-3000 s)")
F["p5_disperser_final_pct"] = _doc(5, "p5_disperser_final_pct", "%", "Final disperser setpoint reached", (90, 100), "[PFD] P5")
F["p5_hopper_dwell_min"] = _doc(5, "p5_hopper_dwell_min", "min", "Gum hopper dwell: last bag -> eductor start", (None, 15), "[PFD] P3")
F["p5_duration_min"] = _doc(5, "p5_duration_min", "min", "Operative duration: VAC start -> slurry/disperser end", (34, 50), "[CRIT] P5")
F["p6_deaeration_s"] = _doc(6, "p6_deaeration_s", "s", "Pre-cook vacuum de-aeration timer", None, "[PBD] 120 s")
F["p6_cook_gate_c"] = _doc(6, "p6_cook_gate_c", "C", "Temperature at the 62C cook gate", (60.0, 65.0), "[PFD] P6")
F["p6_cook_hold_min"] = _doc(6, "p6_cook_hold_min", "min", "Cook hold TIM record duration", (18, 25), "[PFD]/[CRIT] P6")
F["p6_cook_dev_min"] = _doc(6, "p6_cook_dev_min", "min", "Cook hold duration deviation vs 20 min recipe target", (-2, 5), "[PFD] P6")
F["p6_cook_value"] = _doc(6, "p6_cook_value", "C.min", "Hold minutes x (gate temperature - 55C): thermal-dose interaction feature", None, "[CRIT] 'Features' #4 (hypothesis)")
F["p6_disperser_during_cook_pct"] = _doc(6, "p6_disperser_during_cook_pct", "%", "Disperser setpoint during cook (must be 0)", (0, 0), "[PFD] P6")
F["p6_duration_min"] = _doc(6, "p6_duration_min", "min", "Operative duration: de-aeration TIM start -> drives reset", (18, 25), "[CRIT] P6 (cook hold)")
F["p7_silicate_kg"] = _doc(7, "p7_silicate_kg", "kg", "Sodium silicate transferred into gel", (50.6, 53.4), "[PFD] P7 (+0.082 pH/kg)")
F["p7_silicate_dev_kg"] = _doc(7, "p7_silicate_dev_kg", "kg", "Silicate minus 52.0 kg (signed)", (-1.4, 1.4), "[PFD] P7")
F["p7_flush_kg"] = _doc(7, "p7_flush_kg", "kg", "Purified water flush", (24.4, 27.6), "[PFD] P7")
F["p7_agd_run_min"] = _doc(7, "p7_agd_run_min", "min", "Disperser run during silicate incorporation", (260 / 60, 320 / 60), "[PFD] P7")
F["p7_agd_pct"] = _doc(7, "p7_agd_pct", "%", "Disperser setpoint during incorporation", (90, 100), "[PFD] P7")
F["p7_mix_s"] = _doc(7, "p7_mix_s", "s", "Flush mix timer", (160, 200), "[PFD] P7")
F["p7_silicate_mix_dev_s"] = _doc(7, "p7_silicate_mix_dev_s", "s", "Silicate incorporation dispersion deviation vs 280s target", (-20, 40), "[PFD] P7")
F["p7_duration_min"] = _doc(7, "p7_duration_min", "min", "Operative duration: silicate start -> drives stop", (6, 15), "[CRIT] P7")
F["p7_gel_mass_est_kg"] = _doc(7, "p7_gel_mass_est_kg", "kg", "Gel mass by input sum (slurry+gums+water slurry+silicate+flush)", (2335, 2354), "[PFD] P7")
F["p8_vac_actual_mmhg"] = _doc(8, "p8_vac_actual_mmhg", "mmHg", "Mixer main vacuum pull actual", (-600, -530), "[PFD] P8")
F["p8_wav_actual_mmhg"] = _doc(8, "p8_wav_actual_mmhg", "mmHg", "Vacuum at the -550 transfer gate", (-560, -540), "[PFD] P8")
F["p8_gel_kg"] = _doc(8, "p8_gel_kg", "kg", "Gel received in T-153", (2335, 2354), "[PFD] P8")
F["p8_gel_heel_kg"] = _doc(8, "p8_gel_heel_kg", "kg", "Gel input estimate minus received (line hold-up)", None, "[PDF] 4.2 (15-40 kg typical)")
F["p8_transfer_min"] = _doc(8, "p8_transfer_min", "min", "Gel transfer record duration", None, "[PBD] 5 min target")
F["p8_vac_run_min"] = _doc(8, "p8_vac_run_min", "min", "Main vacuum record run time", None, "[PBD] 55 min target")
F["p8_wav_time_min"] = _doc(8, "p8_wav_time_min", "min", "Time to reach the -550 gate", None, "[PBD] 1.5 min")
F["p8_col_actual_c"] = _doc(8, "p8_col_actual_c", "C", "Cooling record actual", (38, 43), "[PFD] P8")
F["p8_agt_pct"] = _doc(8, "p8_agt_pct", "%", "Planetary agitator", (90, 100), "[PFD] P8")
F["p8_scr_pct"] = _doc(8, "p8_scr_pct", "%", "Scraper", (90, 100), "[PFD] P8")
F["p8_hom_pct"] = _doc(8, "p8_hom_pct", "%", "Homogenizer", (70, 100), "[PFD] P8")
F["p8_duration_min"] = _doc(8, "p8_duration_min", "min", "Operative duration: STR -> gel transfer end", None, "statistical")
F["p9_silica_kg"] = _doc(9, "p9_silica_kg", "kg", "Silica inducted", (49.3, 54.7), "[PFD] P9")
F["p9_pcc1_kg"] = _doc(9, "p9_pcc1_kg", "kg", "PCC split 1", (535, 555), "[PFD] P9")
F["p9_pcc2_kg"] = _doc(9, "p9_pcc2_kg", "kg", "PCC split 2", (535, 555), "[PFD] P9")
F["p9_pcc_total_kg"] = _doc(9, "p9_pcc_total_kg", "kg", "PCC total", (1079, 1105), "[PFD] P9")
F["p9_pcc_mixer_kg"] = _doc(9, "p9_pcc_mixer_kg", "kg", "PCC as read by the mixer load cell (sum of 'Chalk Output' splits)", None, "MES cross-check")
F["p9_pcc_transfer_diff_kg"] = _doc(9, "p9_pcc_transfer_diff_kg", "kg", "Mixer-side PCC minus weigh-tank PCC (line hold-up / bridging)", None, "[PDF] 4.2 bottleneck 2")
F["p9_pcc_split_imbalance_kg"] = _doc(9, "p9_pcc_split_imbalance_kg", "kg", "|split1 - split2|", (None, 54.6), "[CRIT] P9 rule 2 (10 % of 546)")
F["p9_wav_weakest_mmhg"] = _doc(9, "p9_wav_weakest_mmhg", "mmHg", "Weakest (least negative) vacuum at any induction gate", (None, -520), "[PFD] P9 interlock")
F["p9_mix_total_s"] = _doc(9, "p9_mix_total_s", "s", "Sum of dispersion holds (180+120+120)", (360, 480), "[PFD] P9")
F["p9_duration_min"] = _doc(9, "p9_duration_min", "min", "Operative duration: first gate -> last hold end", (12, 22), "[CRIT] P9")
F["p10_tio2_kg"] = _doc(10, "p10_tio2_kg", "kg", "TiO2 inducted", (51.5, 52.5), "[PFD] P10")
F["p10_wav_mmhg"] = _doc(10, "p10_wav_mmhg", "mmHg", "Vacuum at TiO2 gate", (-555, -525), "[PFD] P10")
F["p10_hold_s"] = _doc(10, "p10_hold_s", "s", "TiO2 dispersion hold", (50, 90), "[PFD] P10")
F["p10_duration_min"] = _doc(10, "p10_duration_min", "min", "Operative duration: gate -> hold end", (2, 6), "[CRIT] P10")
F["p10_queue_delay_min"] = _doc(10, "p10_queue_delay_min", "min", "Idle time between phase 9 end and phase 10 start", (None, 15), "[CRIT] P10 rule 1")
F["p11_wac_temp_c"] = _doc(11, "p11_wac_temp_c", "C", "Batch temperature at the SLS cooling gate", (41.6, 52.0), "[PFD] P11 (hard <=52)")
F["p11_temp_margin_c"] = _doc(11, "p11_temp_margin_c", "C", "52.0 - temperature at SLS gate", (0, None), "[CRIT] 'Features' #7")
F["p11_wav_mmhg"] = _doc(11, "p11_wav_mmhg", "mmHg", "Vacuum at SLS gate", (-535, -515), "[PFD] P11")
F["p11_sls_kg"] = _doc(11, "p11_sls_kg", "kg", "Liquid SLS dosed", (390.1, 391.4), "[PFD] P11")
F["p11_mix_s"] = _doc(11, "p11_mix_s", "s", "Emulsification hold", (150, 210), "[PFD] P11")
F["p11_cooling_wait_min"] = _doc(11, "p11_cooling_wait_min", "min", "WAC record duration (wait for <=52C)", None, "[PDF] 4.2 cooling lag")
F["p11_duration_min"] = _doc(11, "p11_duration_min", "min", "Operative duration: WAC -> hold end", (3, 10), "[CRIT] P11")
F["p12_rncc_kg"] = _doc(12, "p12_rncc_kg", "kg", "RNCC inducted", (1209.6, 1234.4), "[PFD] P12")
F["p12_rncc_mixer_kg"] = _doc(12, "p12_rncc_mixer_kg", "kg", "RNCC as read by the mixer load cell", None, "MES cross-check")
F["p12_rncc_transfer_diff_kg"] = _doc(12, "p12_rncc_transfer_diff_kg", "kg", "Mixer-side RNCC minus weigh-tank RNCC", None, "[PDF] 4.2")
F["p12_wav_mmhg"] = _doc(12, "p12_wav_mmhg", "mmHg", "Vacuum at RNCC gate", (-535, -515), "[PFD] P12")
F["p12_mix_s"] = _doc(12, "p12_mix_s", "s", "High-load compounding hold", (210, 300), "[PFD] P12")
F["p12_duration_min"] = _doc(12, "p12_duration_min", "min", "Operative duration: gate -> hold end", (5, 12), "[CRIT] P12")
F["p13_wac_temp_c"] = _doc(13, "p13_wac_temp_c", "C", "Batch temperature at the flavor cooling gate", (36.4, 46.0), "[PFD] P13 (hard <=46)")
F["p13_temp_margin_c"] = _doc(13, "p13_temp_margin_c", "C", "46.0 - temperature at flavor gate", (0, None), "[CRIT] 'Features' #7")
F["p13_wav_mmhg"] = _doc(13, "p13_wav_mmhg", "mmHg", "Vacuum at flavor gate", (-525, -505), "[PFD] P13")
F["p13_premix_kg"] = _doc(13, "p13_premix_kg", "kg", "Flavor premix transferred", (71.5, 74.0), "[PFD] P13")
F["p13_flavor_kg"] = _doc(13, "p13_flavor_kg", "kg", "Flavor oil weighed", (48.2, 66.2), "[PFD] P13")
F["p13_benzyl_kg"] = _doc(13, "p13_benzyl_kg", "kg", "Benzyl alcohol weighed", (15.1, 16.1), "[PFD] P13")
F["p13_mix_s"] = _doc(13, "p13_mix_s", "s", "Flavor dispersion hold", (150, 210), "[PFD] P13")
F["p13_cooling_wait_min"] = _doc(13, "p13_cooling_wait_min", "min", "WAC record duration (wait for <=46C)", None, "[PDF] 4.2 cooling lag")
F["p13_duration_min"] = _doc(13, "p13_duration_min", "min", "Operative duration: WAC -> hold end", (4, 10), "[CRIT] P13")
F["p14_vsp_final_mmhg"] = _doc(14, "p14_vsp_final_mmhg", "mmHg", "Final deep-vacuum setpoint", (-760, -700), "[PFD] P14")
F["p14_wav_actual_mmhg"] = _doc(14, "p14_wav_actual_mmhg", "mmHg", "Vacuum at the -695 de-aeration gate", (None, -695), "[PFD] P14")
F["p14_hold_min"] = _doc(14, "p14_hold_min", "min", "De-aeration hold record duration", (10, 12), "[PFD]/[CRIT] P14 (hard floor 10)")
F["p14_hold_dev_min"] = _doc(14, "p14_hold_dev_min", "min", "Deep vacuum de-aeration hold deviation vs 10 min recipe target", (0, 2), "[PFD] P14")
F["p14_drop_kg"] = _doc(14, "p14_drop_kg", "kg", "Finished paste discharged to T-141", (5180, 5220), "[PFD] P14")
F["p14_duration_min"] = _doc(14, "p14_duration_min", "min", "Operative duration: deep-vacuum VSP -> CNF/drop end", (18, 30), "[CRIT] P14")
# cumulative / physics
F["cum_charged_kg"] = _doc(0, "cum_charged_kg", "kg", "Sum of all material masses charged to the main line so far", None, "mass balance")
F["rho_ideal_proj"] = _doc(0, "rho_ideal_proj", "g/cc", "Air-free density from actual masses so far + recipe targets for the rest", (1.6185, 1.6215), "[PDF] 3.2")
F["ph_prior"] = _doc(0, "ph_prior", "pH", "Documented pH prior (9.65 + 0.082 x silicate deviation once dosed)", (9.0, 10.3), "[PFD] P7")
F["vacuum_flag_count"] = _doc(0, "vacuum_flag_count", "count", "Cumulative documented vacuum flags (P5 weak, P8 <-550, P9 >-520, P11 >-515, P13 <-510)", None, "[CRIT] 'Features' #3")
F["mass_flag_count"] = _doc(0, "mass_flag_count", "count", "Cumulative charges outside their capability band (G4)", None, "[CRIT] G4")
F["mass_residual_kg"] = _doc(0, "mass_residual_kg", "kg", "Signed sum of (actual - target) over all charges so far", None, "[CRIT] 'Features' #8")
F["elapsed_min"] = _doc(0, "elapsed_min", "min", "Wall-clock minutes from first record to the end of the current phase", None, "time")
# recent plant history (context): the measured final pH / SG of the batches that FINISHED BEFORE this batch started.
# The plant always has these QA results; they carry the slow drift of raw-material lots, water chemistry and probe
# calibration that the step records cannot see (real history: lag-1 autocorrelation of final pH = 0.54).
F["prev_ph_ewma"] = _doc(0, "prev_ph_ewma", "pH", "Exponentially weighted mean (alpha 0.3) of the measured final pH of the preceding batches", None, "plant history")
F["prev_ph_last"] = _doc(0, "prev_ph_last", "pH", "Measured final pH of the immediately preceding batch", None, "plant history")
F["prev_ph_mean5"] = _doc(0, "prev_ph_mean5", "pH", "Mean measured final pH of the 5 preceding batches", None, "plant history")
F["prev_sg_ewma"] = _doc(0, "prev_sg_ewma", "g/cc", "Exponentially weighted mean (alpha 0.3) of the measured final SG of the preceding batches", None, "plant history")
F["prev_sg_last"] = _doc(0, "prev_sg_last", "g/cc", "Measured final SG of the immediately preceding batch", None, "plant history")
F["prev_sg_mean5"] = _doc(0, "prev_sg_mean5", "g/cc", "Mean measured final SG of the 5 preceding batches", None, "plant history")
F["prev_gap_h"] = _doc(0, "prev_gap_h", "h", "Hours between the start of the preceding batch with a known result and this batch (capped at 24 h)", None, "plant history")

F["train_m1"] = _doc(0, "train_m1", "flag", "Compounding train: 1 = INOCM1, 0 = INOCM3 (INOCM1 runs about 0.016 pH lower on average)", None, "plant history")

TRAIN_CODE = {"INOCM1": 1.0, "INOCM3": 0.0}


def train_code(train) -> float:
    """Numeric code of the compounding train; NaN for a train the models have not seen (then the training median is used)."""
    if train is None or (not isinstance(train, str) and pd.isna(train)):
        return np.nan
    return TRAIN_CODE.get(str(train).strip().upper(), np.nan)


RECENT_ALPHA = 0.3
RECENT_WINDOW = 5
RECENT_MAX_AGE_DAYS = 3         # older results no longer describe the current raw-material / probe state
RECENT_GAP_CAP_H = 24.0         # the gap input is capped: the models never saw longer gaps and must not extrapolate on them
RECENT_MAX_BATCHES = 50
LABEL_PLAUSIBLE = {"ph": (8.0, 11.0), "sg": (1.50, 1.70)}
CONTEXT_FEATURES = ["prev_ph_ewma", "prev_ph_last", "prev_ph_mean5", "prev_sg_ewma", "prev_sg_last", "prev_sg_mean5", "prev_gap_h"]


def norm_batch_id(b) -> str:
    """'04267', '4267', 4267 and '4267.0' are the same batch."""
    s = str(b).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return str(int(s)) if s.isdigit() else s


def recent_history_context(history, batch_start, exclude_batch_id=None) -> dict:
    """
    Context features from the measured results of preceding batches.
    history: iterable of dicts with 'batch_start' (datetime-like), 'batch_id', 'ph', 'sg' (either may be None).
    Only batches that started before `batch_start` (and are not this batch) are used, newest-last.
    All seven features are NaN when nothing is known - the model then falls back to its training medians.
    """
    out = {f: np.nan for f in CONTEXT_FEATURES}
    if batch_start is None or pd.isna(batch_start):
        return out
    bs = pd.Timestamp(batch_start)
    me = norm_batch_id(exclude_batch_id) if exclude_batch_id is not None else None
    by_id = {}            # one entry per batch: a batch uploaded twice, or known from two sources, counts once
    for h in history or []:
        bid = norm_batch_id(h.get("batch_id"))
        if me is not None and bid == me:
            continue
        t = h.get("batch_start")
        if t is None or (not isinstance(t, str) and pd.isna(t)):
            continue
        t = pd.Timestamp(t)
        if t >= bs or (bs - t).days > RECENT_MAX_AGE_DAYS:
            continue
        ph, sg = h.get("ph"), h.get("sg")
        prev = by_id.get(bid)
        if prev is None or (ph is not None and not pd.isna(ph)) or (sg is not None and not pd.isna(sg)):
            by_id[bid] = (t, ph if ph is not None else (prev[1] if prev else None), sg if sg is not None else (prev[2] if prev else None))
    rows = list(by_id.values())
    if not rows:
        return out
    rows.sort(key=lambda r: r[0])
    rows = rows[-RECENT_MAX_BATCHES:]
    out["n_used"] = len(rows)          # not a model input: shown on the dashboard
    out["prev_gap_h"] = min((bs - rows[-1][0]).total_seconds() / 3600.0, RECENT_GAP_CAP_H)
    for t in ("ph", "sg"):
        lo, hi = LABEL_PLAUSIBLE[t]
        vals = [float(v) for _, p, s in rows for v in [p if t == "ph" else s] if v is not None and not pd.isna(v) and lo <= float(v) <= hi]
        if not vals:
            continue
        s = pd.Series(vals)
        out[f"prev_{t}_last"] = vals[-1]
        out[f"prev_{t}_mean5"] = float(s.tail(RECENT_WINDOW).mean())
        out[f"prev_{t}_ewma"] = float(s.ewm(alpha=RECENT_ALPHA).mean().iloc[-1])
    return out


def add_recent_history(ft: pd.DataFrame) -> pd.DataFrame:
    """Training-time context: for every batch in a feature table, the results of the batches that started earlier.
    Uses only labels of other batches (leakage-safe) and exactly the same function as the live engine; each batch only
    looks at the rows inside the age window (sorted search), so this stays fast for thousands of batches."""
    lab = ft.drop_duplicates("batch_id")[["batch_id", "start_time", "ph", "sg"]].sort_values("start_time", kind="stable")
    hist = [{"batch_id": r.batch_id, "batch_start": r.start_time, "ph": r.ph, "sg": r.sg} for r in lab.itertuples()]
    times = pd.to_datetime(lab["start_time"]).values
    window = np.timedelta64(RECENT_MAX_AGE_DAYS + 1, "D")
    ctx = {}
    for r in lab.itertuples():
        if pd.isna(r.start_time):
            ctx[r.batch_id] = recent_history_context([], None); continue
        t = np.datetime64(pd.Timestamp(r.start_time))
        lo, hi = np.searchsorted(times, t - window, "left"), np.searchsorted(times, t, "right")
        ctx[r.batch_id] = recent_history_context(hist[lo:hi], r.start_time, exclude_batch_id=r.batch_id)
    cols = pd.DataFrame({f: ft["batch_id"].map(lambda b, f=f: ctx[b][f]) for f in CONTEXT_FEATURES}, index=ft.index)
    return pd.concat([ft.drop(columns=[c for c in CONTEXT_FEATURES if c in ft.columns]), cols], axis=1)


# ----------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------
def material_actual(row) -> float:
    """
    Actual quantity of a material record.  The MES export carries 'Actual' and 'Actual 2'; in the real batch the
    sorbitol row logged Actual = 558.5 kg against target 1099.85 while Actual 2 = 1102.5 kg.  Rule: use 'Actual'
    unless it deviates > 25 % from target while 'Actual 2' is within 10 % - then use 'Actual 2' (reported as a
    data-quality warning by anomaly.py via the 'actual_substituted' column).
    """
    a, a2, t = row["actual"], row["actual2"], row["target"]
    if pd.notna(a) and pd.notna(t) and t > 0 and abs(a - t) / t > 0.25 and pd.notna(a2) and abs(a2 - t) / t <= 0.10:
        return float(a2)
    if pd.isna(a) and pd.notna(a2):
        return float(a2)
    return float(a) if pd.notna(a) else np.nan


def _dur(r) -> float:
    if pd.notna(r["start_time"]) and pd.notna(r["end_time"]):
        delta = (r["end_time"] - r["start_time"]).total_seconds()
        if delta > 0:
            return delta / 60.0
        # MES exports single-timestamp records (start == end):
        # the timer value in seconds is stored in the 'actual' column.
        if pd.notna(r["actual"]) and r["actual"] > 0:
            return float(r["actual"]) / 60.0
    if pd.notna(r["duration_min"]):
        return float(r["duration_min"])
    # last resort: use actual as seconds if it looks like a timer value (0–7200 s)
    if pd.notna(r.get("actual")) and 0 < r["actual"] <= 7200:
        return float(r["actual"]) / 60.0
    return np.nan


def _sel(g, code=None, mk=None, eq=None, tgt_min=None, tgt_max=None, side=None):
    m = pd.Series(True, index=g.index)
    if code is not None:
        m &= g["code"].isin(code if isinstance(code, (list, tuple, set)) else [code])
    if mk is not None:
        m &= g["material_key"].isin(mk if isinstance(mk, (list, tuple, set)) else [mk])
    if eq is not None:
        m &= g["equipment"] == eq
    if tgt_min is not None:
        m &= g["target"] >= tgt_min
    if tgt_max is not None:
        m &= g["target"] <= tgt_max
    if side is not None:
        m &= g["is_side_prep"] == side
    return g[m]


def _first(g, col="actual"):
    return float(g[col].iloc[0]) if len(g) and pd.notna(g[col].iloc[0]) else np.nan


def _last(g, col="actual"):
    return float(g[col].iloc[-1]) if len(g) and pd.notna(g[col].iloc[-1]) else np.nan


def _sum_mat(g, mk, eq=None, side=None):
    s = _sel(g, mk=mk, eq=eq, side=side)
    s = s[s["is_material"]]
    return float(sum(material_actual(r) for _, r in s.iterrows())) if len(s) else np.nan


def _span(g, start_sel, end_sel):
    """Minutes from the earliest start to the latest end; NaN while any selected record is still running (no end)."""
    if not len(start_sel) or not len(end_sel):
        return np.nan
    if end_sel["end_time"].isna().any() and end_sel["start_time"].notna().any():
        return np.nan
    s = start_sel["start_time"].min(); e = end_sel["end_time"].max()
    return (e - s).total_seconds() / 60.0 if pd.notna(s) and pd.notna(e) else np.nan


# ----------------------------------------------------------------------------------------------
# per-phase extractors (each receives the records of THAT phase only, plus the full available frame for context)
# ----------------------------------------------------------------------------------------------
def _p1(g, _all):
    f = {}
    f["p1_sorbitol_kg"] = _sum_mat(g, "sorbitol_1")
    f["p1_sbc_kg"] = _sum_mat(g, "sbc")
    tim = _sel(g, "TIM")
    f["p1_dissolution_s"] = _last(tim)
    f["p1_dissolution_dev_s"] = f["p1_dissolution_s"] - 900.0 if not np.isnan(f["p1_dissolution_s"]) else np.nan
    f["p1_duration_min"] = _span(g, _sel(g, ["STR", "ADD"]), tim if len(tim) else g)
    return f


def _p2(g, _all):
    f = {}
    for key, name in [("hot_water", "water"), ("kno3", "kno3"), ("smfp", "smfp"), ("saccharin", "saccharin"),
                      ("sorbitol_2", "sorbitol2"), ("arginine", "arginine")]:
        f[f"p2_{name}_kg"] = _sum_mat(g, key)
    tim = _sel(g, "TIM")
    f["p2_dissolution_total_s"] = float(tim["actual"].sum()) if len(tim) else np.nan
    f["p2_dissolution_dev_s"] = f["p2_dissolution_total_s"] - 1200.0 if not np.isnan(f["p2_dissolution_total_s"]) else np.nan
    f["p2_duration_min"] = _span(g, _sel(g, ["STR", "ADD"]), tim if len(tim) else g)
    return f


def _p3(g, _all):
    f = {"p3_cmc_kg": _sum_mat(g, "cmc"), "p3_xanthan_kg": _sum_mat(g, "xanthan")}
    f["p3_gum_total_kg"] = f["p3_cmc_kg"] + f["p3_xanthan_kg"] if not np.isnan(f["p3_cmc_kg"]) else np.nan
    f["p3_duration_min"] = _span(g, g, g[g["is_material"]] if g["is_material"].any() else g)
    return f


def _p4(g, _all):
    f = {}
    f["p4_slurry_in_kg"] = _sum_mat(g, "sorbitol_slurry")
    wah = _sel(g, "WAH")
    f["p4_preheat_gate_c"] = _last(wah)
    hea = _sel(g, "HEA")
    f["p4_heating_peak_c"] = _last(hea)
    f["p4_heating_run_min"] = float(sum(_dur(r) for _, r in hea.iterrows())) if len(hea) else np.nan
    xfr = _sel(g, mk="sorbitol_slurry")
    f["p4_gate_time_min"] = _span(g, xfr if len(xfr) else g, wah) if len(wah) else np.nan
    f["p4_duration_min"] = _span(g, g, wah) if len(wah) else np.nan
    return f


def _p5(g, all_):
    f = {}
    f["p5_vac_actual_mmhg"] = _last(_sel(g, "VAC"))
    f["p5_wav_actual_mmhg"] = _last(_sel(g, "WAV"))
    f["p5_gum_kg"] = _sum_mat(g, "gum_induction")
    f["p5_slurry_kg"] = _sum_mat(g, "water_slurry")
    agd = _sel(g, "AGD")
    f["p5_agd_run_min"] = float(sum(_dur(r) for _, r in agd.iterrows())) if len(agd) else np.nan
    spd = _sel(g, "SPD")
    f["p5_disperser_final_pct"] = max(_last(spd), _last(agd)) if len(spd) or len(agd) else np.nan
    gums = _sel(all_, mk=["cmc", "xanthan"], eq="BD-110")
    educt = _sel(g, mk="gum_induction")
    if len(gums) and len(educt) and pd.notna(gums["end_time"].max()) and pd.notna(educt["start_time"].min()):
        f["p5_hopper_dwell_min"] = (educt["start_time"].min() - gums["end_time"].max()).total_seconds() / 60.0
    else:
        f["p5_hopper_dwell_min"] = np.nan
    ends = g[g["code"].isin(["XFR", "SPD", "SPS", "AGD"])]
    f["p5_duration_min"] = _span(g, _sel(g, ["VAC", "WAV"]) if len(_sel(g, ["VAC", "WAV"])) else g, ends if len(ends) else g)
    return f


def _p6(g, _all):
    f = {}
    tims = _sel(g, "TIM")
    short = tims[tims["target"] < 600]; cook = tims[tims["target"] >= 600]
    f["p6_deaeration_s"] = _last(short)
    f["p6_cook_gate_c"] = _last(_sel(g, "WAH"))
    f["p6_cook_hold_min"] = float(sum(_dur(r) for _, r in cook.iterrows())) if len(cook) else np.nan
    f["p6_cook_dev_min"] = f["p6_cook_hold_min"] - 20.0 if not np.isnan(f["p6_cook_hold_min"]) else np.nan
    f["p6_cook_value"] = (f["p6_cook_hold_min"] * max(f["p6_cook_gate_c"] - 55.0, 0.0)
                          if not np.isnan(f["p6_cook_hold_min"]) and not np.isnan(f["p6_cook_gate_c"]) else np.nan)
    spd = _sel(g, "SPD")
    f["p6_disperser_during_cook_pct"] = _first(spd) if len(spd) else np.nan   # the SPD 0 after the cook
    f["p6_duration_min"] = _span(g, g, g)
    return f


def _p7(g, all_):
    f = {}
    f["p7_silicate_kg"] = _sum_mat(g, "na_silicate", eq="T-133")
    if np.isnan(f["p7_silicate_kg"]):   # fall back to the weigh-tank record if the gel-side transfer is missing
        f["p7_silicate_kg"] = _sum_mat(g, "na_silicate", eq="T-134")
    f["p7_silicate_dev_kg"] = f["p7_silicate_kg"] - 52.0 if not np.isnan(f["p7_silicate_kg"]) else np.nan
    f["p7_flush_kg"] = _sum_mat(g, "water_flush", eq="T-133")
    if np.isnan(f["p7_flush_kg"]):
        f["p7_flush_kg"] = _sum_mat(g, "water_flush", eq="T-134")
    agd = _sel(g, "AGD")
    f["p7_agd_run_min"] = float(sum(_dur(r) for _, r in agd.iterrows())) if len(agd) else np.nan
    f["p7_agd_pct"] = _last(agd)
    f["p7_mix_s"] = _last(_sel(g, "TIM"))
    agd_s = f["p7_agd_run_min"] * 60.0 if not np.isnan(f["p7_agd_run_min"]) else np.nan
    f["p7_silicate_mix_dev_s"] = (agd_s - 280.0) if not np.isnan(agd_s) else (f["p7_mix_s"] - 180.0 if not np.isnan(f["p7_mix_s"]) else np.nan)
    main = g[~g["is_side_prep"]]
    f["p7_duration_min"] = _span(main, main, main) if len(main) else np.nan
    parts = [_sum_mat(all_, "sorbitol_slurry"), _sum_mat(all_, "gum_induction"), _sum_mat(all_, "water_slurry"),
             f["p7_silicate_kg"], f["p7_flush_kg"]]
    f["p7_gel_mass_est_kg"] = float(np.nansum(parts)) if not all(np.isnan(p) for p in parts) else np.nan
    return f


def _p8(g, all_):
    f = {}
    f["p8_vac_actual_mmhg"] = _last(_sel(g, "VAC"))
    wav = _sel(g, "WAV")
    f["p8_wav_actual_mmhg"] = _first(wav)
    f["p8_wav_time_min"] = _dur(wav.iloc[0]) if len(wav) else np.nan
    f["p8_gel_kg"] = _sum_mat(g, "gel_transfer")
    est = _p7(all_[all_["phase"] == 7], all_)["p7_gel_mass_est_kg"] if (all_["phase"] == 7).any() else np.nan
    f["p8_gel_heel_kg"] = est - f["p8_gel_kg"] if not np.isnan(est) and not np.isnan(f["p8_gel_kg"]) else np.nan
    xfr = _sel(g, mk="gel_transfer")
    f["p8_transfer_min"] = _dur(xfr.iloc[0]) if len(xfr) else np.nan
    vac = _sel(g, "VAC")
    f["p8_vac_run_min"] = _dur(vac.iloc[0]) if len(vac) else np.nan
    f["p8_col_actual_c"] = _last(_sel(g, "COL"))
    f["p8_agt_pct"] = _last(_sel(g, "AGT")); f["p8_scr_pct"] = _last(_sel(g, "SCR")); f["p8_hom_pct"] = _last(_sel(g, "HOM"))
    f["p8_duration_min"] = _span(g, g, xfr if len(xfr) else g)
    return f


def _p9(g, _all):
    f = {}
    f["p9_silica_kg"] = _sum_mat(g, "silica", eq="T-153")
    if np.isnan(f["p9_silica_kg"]):
        f["p9_silica_kg"] = _sum_mat(g, "silica", eq="T-343")

    pcc = _sel(g, mk="pcc", eq="T-153")
    if not len(pcc):
        pcc = _sel(g, mk="pcc", eq="T-342")
        pcc = pcc[pcc["is_material"]]
    vals = [material_actual(r) for _, r in pcc.iterrows()]
    f["p9_pcc1_kg"] = vals[0] if len(vals) > 0 else np.nan
    f["p9_pcc2_kg"] = vals[1] if len(vals) > 1 else np.nan
    tank = _sum_mat(g, "pcc", eq="T-342")
    f["p9_pcc_mixer_kg"] = float(np.sum(vals)) if vals else np.nan
    f["p9_pcc_total_kg"] = tank if not np.isnan(tank) else f["p9_pcc_mixer_kg"]
    f["p9_pcc_transfer_diff_kg"] = f["p9_pcc_mixer_kg"] - tank if vals and not np.isnan(tank) else np.nan
    f["p9_pcc_split_imbalance_kg"] = abs(vals[0] - vals[1]) if len(vals) > 1 else np.nan

    wav = _sel(g, "WAV", eq="T-153")
    if not len(wav):
        wav = _sel(g, "WAV", eq="T-342")
    f["p9_wav_weakest_mmhg"] = float(wav["actual"].max()) if len(wav) and wav["actual"].notna().any() else np.nan

    tim = _sel(g, "TIM", eq="T-153")
    if not len(tim):
        tim = _sel(g, "TIM", eq="T-342")
    if len(tim):
        valid_tim = tim[tim["actual"].between(1, 7200, inclusive="both")]
        f["p9_mix_total_s"] = float(valid_tim["actual"].sum()) if len(valid_tim) else np.nan
    else:
        f["p9_mix_total_s"] = np.nan

    main = g[g["equipment"] == "T-153"]
    if not len(main):
        main = g[g["equipment"].isin(["T-342", "T-343"])]
    f["p9_duration_min"] = _span(main, main, main) if len(main) else np.nan
    return f


def _p10(g, all_):
    f = {}
    f["p10_tio2_kg"] = _sum_mat(g, "tio2", eq="T-153")
    if np.isnan(f["p10_tio2_kg"]):
        f["p10_tio2_kg"] = _sum_mat(g, "tio2", eq="T-347")

    wav = _sel(g, "WAV", eq="T-153")
    if not len(wav):
        wav = _sel(g, "WAV", eq="T-347")
    f["p10_wav_mmhg"] = _first(wav)

    tim = _sel(g, "TIM", eq="T-153")
    if not len(tim):
        tim = _sel(g, "TIM", eq="T-347")
    if len(tim):
        valid_tim = tim[tim["actual"].between(1, 7200, inclusive="both")]
        f["p10_hold_s"] = _last(valid_tim) if len(valid_tim) else np.nan
    else:
        f["p10_hold_s"] = np.nan

    main = g[g["equipment"] == "T-153"]
    if not len(main):
        main = g[g["equipment"] == "T-347"]
    f["p10_duration_min"] = _span(main, main, main) if len(main) else np.nan
    p9 = all_[(all_["phase"] == 9) & (all_["equipment"] == "T-153")]
    if len(p9) and len(main) and pd.notna(p9["end_time"].max()) and pd.notna(main["start_time"].min()):
        f["p10_queue_delay_min"] = max((main["start_time"].min() - p9["end_time"].max()).total_seconds() / 60.0, 0.0)
    else:
        f["p10_queue_delay_min"] = np.nan
    return f


def _p11(g, _all):
    f = {}
    wac = _sel(g, "WAC")
    f["p11_wac_temp_c"] = _last(wac)
    f["p11_temp_margin_c"] = 52.0 - f["p11_wac_temp_c"] if not np.isnan(f["p11_wac_temp_c"]) else np.nan
    f["p11_cooling_wait_min"] = float(sum(_dur(r) for _, r in wac.iterrows())) if len(wac) else np.nan
    f["p11_wav_mmhg"] = _first(_sel(g, "WAV", eq="T-153"))
    f["p11_sls_kg"] = _sum_mat(g, "sls", eq="T-153")
    if np.isnan(f["p11_sls_kg"]):
        f["p11_sls_kg"] = _sum_mat(g, "sls", eq="T-148")
    f["p11_mix_s"] = _last(_sel(g, "TIM", eq="T-153"))
    main = g[g["equipment"] == "T-153"]
    f["p11_duration_min"] = _span(main, main, main) if len(main) else np.nan
    return f


def _p12(g, _all):
    f = {}
    tank = _sum_mat(g, "rncc", eq="T-342")
    f["p12_rncc_mixer_kg"] = _sum_mat(g, "rncc", eq="T-153")
    f["p12_rncc_kg"] = tank if not np.isnan(tank) else f["p12_rncc_mixer_kg"]
    f["p12_rncc_transfer_diff_kg"] = (f["p12_rncc_mixer_kg"] - tank
                                      if not np.isnan(tank) and not np.isnan(f["p12_rncc_mixer_kg"]) else np.nan)
    f["p12_wav_mmhg"] = _first(_sel(g, "WAV", eq="T-153"))
    f["p12_mix_s"] = _last(_sel(g, "TIM", eq="T-153"))
    main = g[g["equipment"] == "T-153"]
    f["p12_duration_min"] = _span(main, main, main) if len(main) else np.nan
    return f


def _p13(g, _all):
    f = {}
    wac = _sel(g, "WAC")
    f["p13_wac_temp_c"] = _last(wac)
    f["p13_temp_margin_c"] = 46.0 - f["p13_wac_temp_c"] if not np.isnan(f["p13_wac_temp_c"]) else np.nan
    f["p13_cooling_wait_min"] = float(sum(_dur(r) for _, r in wac.iterrows())) if len(wac) else np.nan
    f["p13_wav_mmhg"] = _first(_sel(g, "WAV", eq="T-153"))
    f["p13_premix_kg"] = _sum_mat(g, "flavor_premix", eq="T-153")
    f["p13_flavor_kg"] = _sum_mat(g, "flavor", eq="T-345")
    f["p13_benzyl_kg"] = _sum_mat(g, "benzyl", eq="T-150")
    if np.isnan(f["p13_benzyl_kg"]):
        f["p13_benzyl_kg"] = _sum_mat(g, "benzyl", eq="T-345")
    if np.isnan(f["p13_premix_kg"]) and not np.isnan(f["p13_flavor_kg"]):
        f["p13_premix_kg"] = f["p13_flavor_kg"] + (0 if np.isnan(f["p13_benzyl_kg"]) else f["p13_benzyl_kg"])
    f["p13_mix_s"] = _last(_sel(g, "TIM", eq="T-153"))
    main = g[g["equipment"] == "T-153"]
    f["p13_duration_min"] = _span(main, main, main) if len(main) else np.nan
    return f


def _p14(g, _all):
    f = {}
    vsp = _sel(g, "VSP", eq="T-153")
    f["p14_vsp_final_mmhg"] = float(vsp["target"].min()) if len(vsp) else np.nan
    f["p14_wav_actual_mmhg"] = _last(_sel(g, "WAV", eq="T-153"))
    tim = _sel(g, "TIM", eq="T-153")
    # De-aeration hold: isolate the >=10 min (>=600s) deep vacuum hold if present, else sum holds
    long_hold = tim[tim["target"] >= 600] if len(tim) else pd.DataFrame()
    if len(long_hold):
        f["p14_hold_min"] = float(sum(_dur(r) for _, r in long_hold.iterrows()))
    else:
        f["p14_hold_min"] = float(sum(_dur(r) for _, r in tim.iterrows())) if len(tim) else np.nan
    f["p14_hold_dev_min"] = f["p14_hold_min"] - 10.0 if not np.isnan(f["p14_hold_min"]) else np.nan
    f["p14_drop_kg"] = _sum_mat(g, "batch_drop")
    if np.isnan(f["p14_drop_kg"]):
        # fallback: check drop in all_ or without equipment filter
        drop_recs = g[g["material_key"] == "batch_drop"]
        if len(drop_recs):
            f["p14_drop_kg"] = float(drop_recs["actual"].iloc[-1])
    f["p14_duration_min"] = _span(g, g, g)
    return f


EXTRACTORS = {1: _p1, 2: _p2, 3: _p3, 4: _p4, 5: _p5, 6: _p6, 7: _p7, 8: _p8, 9: _p9, 10: _p10, 11: _p11,
              12: _p12, 13: _p13, 14: _p14}

# material keys available by phase for the cumulative mass balance
_MATERIAL_PHASE = {m["key"]: m["phase"] for m in MATERIAL_BY_KEY.values() if not m.get("derived")}
_FEATURE_FOR_MATERIAL = {
    "sorbitol_1": "p1_sorbitol_kg", "sbc": "p1_sbc_kg", "hot_water": "p2_water_kg", "kno3": "p2_kno3_kg", "smfp": "p2_smfp_kg",
    "saccharin": "p2_saccharin_kg", "sorbitol_2": "p2_sorbitol2_kg", "arginine": "p2_arginine_kg", "cmc": "p3_cmc_kg",
    "xanthan": "p3_xanthan_kg", "na_silicate": "p7_silicate_kg", "water_flush": "p7_flush_kg", "silica": "p9_silica_kg",
    "pcc": "p9_pcc_total_kg", "tio2": "p10_tio2_kg", "sls": "p11_sls_kg", "rncc": "p12_rncc_kg", "flavor": "p13_flavor_kg",
    "benzyl": "p13_benzyl_kg",
}


def phase_feature_cache(records: pd.DataFrame) -> dict:
    """Run every phase extractor once (phase n only sees records of phases <= n).  {n: feature dict}."""
    cache = {}
    records = records.sort_values(["start_time", "step"], na_position="last", kind="stable")
    for n in range(1, 15):
        avail = records_through_phase(records, n)
        g = avail[avail["phase"] == n]
        if g.empty:
            continue
        cache[n] = EXTRACTORS[n](g, avail)
    return cache


def features_through_phase(records: pd.DataFrame, k: int, cache: dict | None = None, context: dict | None = None) -> dict:
    """All features legitimately available when phase k is the current phase.
    context: recent plant-history features (recent_history_context); NaN when not supplied."""
    if cache is None:
        cache = phase_feature_cache(records)
    records = records.sort_values(["start_time", "step"], na_position="last", kind="stable")
    feats = {f: np.nan for f in CONTEXT_FEATURES}
    if context:
        feats.update({f: context.get(f, np.nan) for f in CONTEXT_FEATURES})
    feats["train_m1"] = train_code(records["train"].dropna().iloc[0]) if "train" in records and records["train"].notna().any() else np.nan
    for n in range(1, k + 1):
        if n in cache:
            feats.update(cache[n])
    # cumulative / physics
    masses = {}
    for key, fname in _FEATURE_FOR_MATERIAL.items():
        if _MATERIAL_PHASE[key] <= k and fname in feats and not np.isnan(feats[fname]):
            masses[key] = feats[fname]
    feats["cum_charged_kg"] = float(sum(masses.values())) if masses else np.nan
    rho, _ = rho_ideal_from_masses(masses, use_targets_for_missing=True)
    feats["rho_ideal_proj"] = rho
    pp = ph_prior(feats.get("p7_silicate_kg", np.nan) if k >= 7 else None, feats.get("p7_flush_kg", np.nan) if k >= 7 else None)
    feats["ph_prior"] = pp["ph"]
    # documented flag counts
    vflags = 0
    if k >= 5 and feats.get("p5_wav_actual_mmhg", np.nan) > -400: vflags += 1
    if k >= 8 and feats.get("p8_wav_actual_mmhg", np.nan) > -550: vflags += 1
    if k >= 9 and feats.get("p9_wav_weakest_mmhg", np.nan) > -520: vflags += 1
    if k >= 11 and feats.get("p11_wav_mmhg", np.nan) > -515: vflags += 1
    if k >= 13 and feats.get("p13_wav_mmhg", np.nan) < -530: vflags += 1
    feats["vacuum_flag_count"] = float(vflags)
    mflags, resid = 0, 0.0
    for key, kg in masses.items():
        m = MATERIAL_BY_KEY[key]
        lo, hi = m["band"]
        if kg < lo or kg > hi:
            mflags += 1
        resid += kg - m["target"]
    feats["mass_flag_count"] = float(mflags)
    feats["mass_residual_kg"] = float(resid) if masses else np.nan
    t0 = records["start_time"].min()
    avail = records_through_phase(records, k)
    tk = avail["end_time"].max() if avail["end_time"].notna().any() else avail["start_time"].max()
    feats["elapsed_min"] = (tk - t0).total_seconds() / 60.0 if pd.notna(t0) and pd.notna(tk) else np.nan
    return feats


def feature_names_for_phase(k: int) -> list:
    names = [d["feature"] for d in FEATURE_DOC if 0 < d["phase"] <= k]
    names += [d["feature"] for d in FEATURE_DOC if d["phase"] == 0]
    return names


def labels_from_records(records: pd.DataFrame) -> dict:
    """Final pH / SG from the PHC / SPG records (never used as features)."""
    out = {"ph": np.nan, "sg": np.nan}
    for code, key in (("PHC", "ph"), ("SPG", "sg")):
        g = records[records["code"] == code]
        if len(g) and g["actual"].notna().any():
            out[key] = float(g["actual"].dropna().iloc[-1])
    return out


def feature_table(batches: dict) -> pd.DataFrame:
    """
    batches: {batch_id: mapped records}.  Returns one row per (batch, phase k) with features through k and labels.
    """
    rows = []
    for bid, rec in batches.items():
        lab = labels_from_records(rec)
        train = rec["train"].dropna().iloc[0] if "train" in rec and rec["train"].notna().any() else None
        present = sorted(int(p) for p in rec["phase"].dropna().unique())
        cache = phase_feature_cache(rec)
        for k in range(1, 15):
            if k not in present:
                continue
            f = features_through_phase(rec, k, cache)
            f.update(batch_id=bid, phase=k, ph=lab["ph"], sg=lab["sg"], start_time=rec["start_time"].min(), train=train)
            rows.append(f)
    ft = pd.DataFrame(rows)
    return add_recent_history(ft) if len(ft) else ft

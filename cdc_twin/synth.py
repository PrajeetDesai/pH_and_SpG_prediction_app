"""
SYNTHETIC DEMONSTRATION DATA GENERATOR  -  clearly labelled, never to be confused with plant history.

Why it exists
-------------
The attachments contain only TWO fully labelled real batches (04267 and 04380).  That is enough to prove the
ingest -> phase mapping -> feature -> physics pipeline on real records, but not to train or honestly validate a
regression model.  This generator produces batches in the EXACT MES step-record layout of batch 04267 so the
whole pipeline (training, batch-grouped validation, golden envelope, anomaly detection, dashboard) can be exercised
end-to-end.  When the real multi-batch export is available, run scripts/train.py on it instead - nothing else changes.

What is documented vs. assumed
------------------------------
* Setpoints, targets, operating bands, interlocks, step sequence: from the source documents (knowledge.py).
* Typical spreads: derived from the documented capability bands ([GB] capability sheet) and the cycle-time audit ([PDF] 4.2).
* Anomaly modes: the documented failure modes (weak vacuum at SLS, short de-aeration hold, silicate under-dose,
  incomplete flush, hot SLS/flavour gates, cook below 60C, PCC split imbalance, queue delays ...).
* LABEL GENERATION (final pH, SG): the only documented quantitative relations are the +0.082 pH/kg silicate lever
  and SG = rho_ideal*(1-eps_air).  Every other coefficient in LABEL_MODEL below is an ASSUMPTION chosen only to give
  the documented *direction* a plausible magnitude.  Model accuracy on this data therefore measures the pipeline's
  ability to recover a known synthetic relationship - NOT real plant predictability.
"""
from __future__ import annotations
import io, json, zipfile, random, math, pathlib
from dataclasses import dataclass, field
import numpy as np
import pandas as pd

from .physics import rho_ideal_from_masses, sg_from_air
from .knowledge import PH_SENSITIVITY_SILICATE_PER_KG

STEP_COLS = ["Step", "Unit Code", "Unit / Equipment", "Procedure (Phase/Material)", "Operation", "Category",
             "Start Time", "End Time", "Duration (min)", "Target", "Actual", "Actual 2", "UOM", "Stage #"]

UNITS = {  # key: (MES code, display name, stage #)
    "T-131": ("M3331", "Sorbitol Weigh Tank T-331", 1), "T-135": ("M3335", "DI Water Weigh Tank T-335", 2),
    "BD-110": ("M3310", "Bag Dump Hopper BD-330", 3), "T-133": ("M3333", "GEL Weigh Tank T-333", 4),
    "T-150": ("M3350", "Benzyl Alcohol Weigh Tank T-350", 5), "T-343": ("M3343", "Abrasive Powder Tank T-343 (Silica)", 6),
    "T-347": ("M3347", "TiO2 Weigh Hopper T-347", 7), "T-148": ("M3348", "Liquid SLS Weigh Tank T-348", 8),
    "T-342": ("M3342", "Abrasive Powder Tank T-342 (Calcium Carbonate)", 9), "T-134": ("M3334", "NaOH/NA Weigh Tank T-334", 10),
    "T-345": ("M3345", "Flavor Weigh Tank T-345", 11), "T-153": ("M3353", "Liyuan Mixer Weigh Tank T-353", 12),
    "T-141": ("M3341", "Drop Tank T-341", 13),
}
OPS = {
    "STR": ("Tank Start / Initialize — phase begins, tank reset & initial weight capture", "Process"),
    "AGT": ("Agitation — agitator run at set speed (%) during hold/mix step", "Process"),
    "TIM": ("Timer Hold — timed mixing / reaction / soak step (no material movement)", "Process"),
    "SPS": ("Speed Set (Standard) — agitator speed setpoint change", "Process"),
    "SPD": ("Speed Set (Discharge) — pump/agitator discharge speed setpoint", "Process"),
    "HEA": ("Heating — jacket heating ramp toward target temperature", "Process"),
    "WAH": ("Wait-for-Heat — hold / confirm heating temperature setpoint reached", "Process"),
    "VAC": ("Vacuum Draw — vessel vacuum pulled down toward target level", "Process"),
    "WAV": ("Wait-for-Vacuum — hold / confirm vacuum setpoint reached", "Process"),
    "AGD": ("Agitator Discharge — high-speed agitation run during material transfer/discharge", "Process"),
    "VSP": ("Vacuum Setpoint — vacuum target value entry/change", "Process"),
    "HSP": ("Heat Setpoint — heating target value entry/change", "Process"),
    "COL": ("Cooling — jacket cooling ramp toward target temperature", "Process"),
    "SCR": ("Scraper — scraper blade running (wall/product removal)", "Process"),
    "HOM": ("Homogenizer — homogenizer / high-shear mixer running", "Process"),
    "WAC": ("Wait-for-Cool — hold / confirm cooling temperature reached", "Process"),
    "PHC": ("pH Check — in-process pH measurement", "Process"),
    "SPG": ("Specific Gravity Check — in-process density measurement", "Process"),
    "CNF": ("Confirm — phase/batch completion confirmation", "Process"),
}

# --------------------------------------------------------------------------------------------
# LABEL MODEL - documented terms are marked [DOC]; everything else [ASSUMED]
# --------------------------------------------------------------------------------------------
LABEL_MODEL = {
    "ph_nominal": 9.65,                                   # [DOC] PFD Phase-14 target
    "ph_per_kg_silicate": PH_SENSITIVITY_SILICATE_PER_KG, # [DOC] +0.082 pH/kg
    "ph_per_kg_sbc": 0.012,                               # [ASSUMED] direction documented (buffer), magnitude not
    "ph_per_kg_arginine": 0.006,                          # [ASSUMED]
    "ph_flush_loss_fraction": 0.35,                       # [ASSUMED] fraction of silicate stranded per unit of missing flush
    "ph_cook_incomplete_drift": -0.12,                    # [ASSUMED] gate < 60C or hold < 18 min -> low-side drift
    "ph_noise_sd": 0.07,                                  # [DOC-anchored] +/-0.07 pH lock uncertainty [PDF] 4.3, used as 1 sd; the two real batches differ by 0.13 at near-identical inputs
    "eps_base": 0.0008,                                   # [ASSUMED] residual micro-air in a good batch
    "eps_p5_weak_vac_high_shear": 0.0015,                 # [ASSUMED] direction documented
    "eps_p8_weak_vac": 0.0035,                            # [ASSUMED] direction documented (G2)
    "eps_p9_weak_vac": 0.0020,                            # [ASSUMED]
    "eps_p11_weak_vac": 0.0045,                           # [ASSUMED] direction documented ("foam stabilisation")
    "eps_p11_hot_gate": 0.0060,                           # [ASSUMED] >52C documented as 'permanently entraps air'
    "eps_p11_per_degC_above_48": 0.0006,                  # [ASSUMED]
    "eps_p14_short_hold_per_min": 0.0030,                 # [ASSUMED] direction documented ("under-dense paste")
    "eps_p14_gate_missed": 0.0040,                        # [ASSUMED]
    "eps_p14_long_hold_relief": -0.0004,                  # [ASSUMED] compensating action in [CRIT] P14 rule 2
    "eps_noise_sd": 0.0012,                               # [ASSUMED]
}

ANOMALY_RATES = {   # per-batch probabilities of the documented failure modes
    "silicate_under": 0.04, "silicate_over": 0.02, "flush_short": 0.04, "cook_low_temp": 0.05, "cook_short": 0.03,
    "cook_long": 0.03, "p5_weak_vac": 0.06, "p8_weak_vac": 0.04, "p9_weak_vac": 0.05, "p11_weak_vac": 0.06,
    "p11_hot_gate": 0.04, "p13_hot_gate": 0.05, "p13_deep_vac": 0.06, "p14_short_hold": 0.04, "p14_long_hold": 0.05,
    "p14_gate_missed": 0.02, "tio2_queue": 0.08, "heating_slow": 0.12, "agd_long": 0.05, "pcc_split_uneven": 0.08,
    "hopper_dwell_long": 0.08, "sls_cooling_lag": 0.12, "mass_outlier": 0.03,
}


@dataclass
class Scenario:
    rng: random.Random
    latent: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)

    def n(self, mu, sd, lo=None, hi=None):
        v = self.rng.gauss(mu, sd)
        if lo is not None: v = max(lo, v)
        if hi is not None: v = min(hi, v)
        return v

    def flag(self, name):
        if self.rng.random() < ANOMALY_RATES[name]:
            self.flags.append(name); return True
        return False


def draw_scenario(seed: int) -> Scenario:
    rng = random.Random(seed); s = Scenario(rng); L = s.latent
    # --- masses (sd from capability bands / 6; occasional outliers) ---
    def mass(mu, band, sd_scale=1.0):
        sd = (band[1] - band[0]) / 6.0 * sd_scale
        return s.n(mu, sd)
    L["sorbitol_1"] = mass(1100.0, (1098.13, 1101.57))
    L["sbc"] = [s.n(13.04, 0.08) for _ in range(2)]
    L["hot_water"] = mass(486.5, (484.68, 488.24))
    L["kno3"] = [s.n(13.03, 0.06) for _ in range(2)]
    L["smfp"] = [s.n(13.22, 0.05) for _ in range(3)]
    L["saccharin"] = s.n(14.08, 0.05)
    L["sorbitol_2"] = mass(460.0, (458.65, 461.65))
    L["arginine"] = [s.n(13.12, 0.06) for _ in range(6)]
    L["cmc"] = [s.n(13.04, 0.05) for _ in range(2)]
    L["xanthan"] = s.n(10.44, 0.04)
    L["silica"] = s.n(52.0, 0.35)
    L["tio2"] = [s.n(13.04, 0.04) for _ in range(4)]
    L["sls"] = s.n(390.7, 0.25)
    L["pcc"] = s.n(1092.0, 2.5)
    L["rncc"] = s.n(1221.0, 5.0)
    L["flavor"] = s.n(57.25, 0.12)
    L["benzyl"] = s.n(15.7, 0.12)
    L["silicate"] = s.n(52.0, 0.45)
    if s.flag("silicate_under"): L["silicate"] = rng.uniform(47.5, 50.5)
    elif s.flag("silicate_over"): L["silicate"] = rng.uniform(53.5, 55.5)
    L["flush"] = s.n(26.1, 0.5)
    if s.flag("flush_short"): L["flush"] = rng.uniform(16.0, 24.0)
    if s.flag("mass_outlier"):
        which = rng.choice(["pcc", "rncc", "sorbitol_1", "sls"])
        L[which] *= rng.choice([0.975, 1.02])
    # --- gel kettle ---
    L["preheat_gate"] = s.n(52.62, 0.15, lo=52.3)
    L["heating_run"] = s.n(27.0, 3.0, lo=18) if not s.flag("heating_slow") else rng.uniform(38, 50)
    L["gate_time"] = max(8.0, L["heating_run"] * s.n(0.45, 0.06))
    L["p5_vac"] = s.n(-420, 12, hi=-401) if not s.flag("p5_weak_vac") else rng.uniform(-399, -375)
    L["p5_wav"] = L["p5_vac"] + s.n(-3, 8)
    L["agd_run"] = s.n(39.5, 2.5, lo=34) if not s.flag("agd_long") else rng.uniform(47, 53)
    L["hopper_dwell"] = s.n(9.5, 2.5, lo=2) if not s.flag("hopper_dwell_long") else rng.uniform(16, 28)
    L["cook_gate"] = s.n(62.0, 0.5, lo=60.2) if not s.flag("cook_low_temp") else rng.uniform(59.3, 60.0)
    L["cook_hold"] = s.n(20.05, 0.05)
    if s.flag("cook_short"): L["cook_hold"] = rng.uniform(14.0, 18.0)
    elif s.flag("cook_long"): L["cook_hold"] = rng.uniform(25.0, 31.0)
    L["agd7_pct"] = 100.0 if rng.random() > 0.03 else rng.choice([80.0, 90.0])
    # --- Liyuan ---
    L["p8_vac"] = s.n(-640, 35, hi=-552) if not s.flag("p8_weak_vac") else rng.uniform(-549, -515)
    L["p8_wav"] = s.n(-552, 2.0) if "p8_weak_vac" not in s.flags else L["p8_vac"] + s.n(0, 1)
    L["gel_loss"] = s.n(3.0, 4.0)
    L["p9_wavs"] = [s.n(-552, 14) for _ in range(3)]
    if s.flag("p9_weak_vac"): L["p9_wavs"][rng.randrange(3)] = rng.uniform(-519, -498)
    L["pcc_splits"] = [L["pcc"] / 2 * s.n(1.0, 0.02) for _ in range(2)]
    if s.flag("pcc_split_uneven"):
        d = rng.uniform(60, 110); L["pcc_splits"] = [L["pcc"] / 2 + d / 2, L["pcc"] / 2 - d / 2]
    L["pcc_mixer_bias"] = s.n(40, 25)       # mixer load cell reads PCC high and RNCC low (line hold-up, real batch: +61/-68)
    L["p10_wav"] = s.n(-550, 8)
    L["tio2_queue"] = abs(s.n(0.5, 0.8)) if not s.flag("tio2_queue") else rng.uniform(18, 45)
    L["sls_wait"] = abs(s.n(1.5, 1.5)) if not s.flag("sls_cooling_lag") else rng.uniform(12, 22)
    L["p11_temp"] = s.n(46.8, 2.6, lo=41.5, hi=51.9) if not s.flag("p11_hot_gate") else rng.uniform(52.1, 55.6)
    L["p11_wav"] = s.n(-526, 6, hi=-516) if not s.flag("p11_weak_vac") else rng.uniform(-514, -496)
    L["p12_wav"] = s.n(-555, 15)
    L["flavor_wait"] = abs(s.n(1.0, 1.0))
    L["p13_temp"] = s.n(42.6, 2.2, lo=36.4, hi=45.9) if not s.flag("p13_hot_gate") else rng.uniform(46.1, 48.0)
    L["p13_wav"] = s.n(-522, 7, lo=-529) if not s.flag("p13_deep_vac") else rng.uniform(-560, -531)
    L["p14_vsp"] = -750.0 if rng.random() > 0.03 else -700.0
    L["p14_wav"] = s.n(-695.7, 0.25) if not s.flag("p14_gate_missed") else rng.uniform(-694.9, -690)
    L["p14_hold"] = s.n(10.03, 0.03)
    if s.flag("p14_short_hold"): L["p14_hold"] = rng.uniform(6.5, 9.5)
    elif s.flag("p14_long_hold"): L["p14_hold"] = rng.uniform(11.8, 12.5)
    L["drop_loss"] = s.n(22, 10, lo=5)
    return s


def labels_for(s: Scenario) -> dict:
    """Synthetic 'truth' - see LABEL_MODEL docstring.  Returns ph, sg, eps_air, rho_ideal."""
    L, M, rng = s.latent, LABEL_MODEL, s.rng
    masses = dict(sorbitol_1=L["sorbitol_1"], sbc=sum(L["sbc"]), hot_water=L["hot_water"], kno3=sum(L["kno3"]),
                  smfp=sum(L["smfp"]), saccharin=L["saccharin"], sorbitol_2=L["sorbitol_2"], arginine=sum(L["arginine"]),
                  cmc=sum(L["cmc"]), xanthan=L["xanthan"], na_silicate=L["silicate"], water_flush=L["flush"],
                  silica=L["silica"], pcc=L["pcc"], tio2=sum(L["tio2"]), sls=L["sls"], rncc=L["rncc"],
                  flavor=L["flavor"], benzyl=L["benzyl"])
    rho, _ = rho_ideal_from_masses(masses, use_targets_for_missing=False)
    # pH
    eff_sil = L["silicate"] * (1 - M["ph_flush_loss_fraction"] * max(0.0, (24.4 - L["flush"]) / 26.0))
    ph = (M["ph_nominal"] + M["ph_per_kg_silicate"] * (eff_sil - 52.0)
          + M["ph_per_kg_sbc"] * (sum(L["sbc"]) - 26.0) + M["ph_per_kg_arginine"] * (sum(L["arginine"]) - 78.0))
    if L["cook_gate"] < 60.0 or L["cook_hold"] < 18.0:
        ph += M["ph_cook_incomplete_drift"] * rng.uniform(0.5, 1.0)
    ph += rng.gauss(0, M["ph_noise_sd"])
    # SG via entrained air
    eps = M["eps_base"]
    if L["p5_wav"] > -400: eps += M["eps_p5_weak_vac_high_shear"]
    if L["p8_wav"] > -550: eps += M["eps_p8_weak_vac"]
    if max(L["p9_wavs"]) > -520: eps += M["eps_p9_weak_vac"]
    if L["p11_wav"] > -515: eps += M["eps_p11_weak_vac"]
    if L["p11_temp"] > 52.0: eps += M["eps_p11_hot_gate"]
    eps += M["eps_p11_per_degC_above_48"] * max(0.0, L["p11_temp"] - 48.0)
    eps += M["eps_p14_short_hold_per_min"] * max(0.0, 10.0 - L["p14_hold"])
    if L["p14_wav"] > -695.0: eps += M["eps_p14_gate_missed"]
    if L["p14_hold"] >= 11.8: eps += M["eps_p14_long_hold_relief"]
    eps = max(0.0002, eps + rng.gauss(0, M["eps_noise_sd"]))
    sg = sg_from_air(rho, eps)
    return dict(ph=round(ph, 2), sg=round(sg, 3), eps_air=eps, rho_ideal=rho, ph_exact=ph, sg_exact=sg)


# --------------------------------------------------------------------------------------------
# step-record builder
# --------------------------------------------------------------------------------------------
class _Builder:
    def __init__(self, t0: pd.Timestamp, rng: random.Random):
        self.t0, self.rng, self.rows = t0, rng, []

    def add(self, unit, proc, code_or_mat, start_min, dur_min, target, actual, actual2=None, uom=None):
        code, name, stage = UNITS[unit]
        if code_or_mat in OPS:
            op, cat = OPS[code_or_mat]
        elif "output" in code_or_mat.lower() or code_or_mat == "CDC (Batch Drop)":
            op, cat = f"Material Transfer — metered transfer of {code_or_mat} from upstream unit", "Transfer"
        else:
            op, cat = f"Material Charging — weigh & dose {code_or_mat} into vessel", "Charge"
        st = self.t0 + pd.Timedelta(minutes=start_min)
        en = st + pd.Timedelta(minutes=max(dur_min, 0.0))
        self.rows.append([code, name, code_or_mat, op, cat, st, en, round(max(dur_min, 0.0), 6),
                          None if target is None else round(target, 2),
                          None if actual is None else round(actual, 3 if uom == "gm/cc" else 2),
                          None if actual2 is None else round(actual2, 2), uom, stage])

    def frame(self):
        df = pd.DataFrame(self.rows, columns=STEP_COLS[1:])
        df = df.sort_values(["Stage #", "Start Time"], kind="stable").reset_index(drop=True)
        df.insert(0, "Step", range(1, len(df) + 1))
        df["Start Time"] = df["Start Time"].dt.strftime("%Y-%m-%d %H:%M:%S")
        df["End Time"] = df["End Time"].dt.strftime("%Y-%m-%d %H:%M:%S")
        return df


def build_batch(seed: int, batch_id: str, t0: pd.Timestamp, lot: str) -> tuple[pd.DataFrame, dict]:
    s = draw_scenario(seed); L = s.latent; rng = s.rng
    b = _Builder(t0, rng)
    j = lambda mu, sd=0.2: max(0.05, rng.gauss(mu, sd))   # noqa: E731  small timing jitter
    bag = lambda kg: kg + rng.choice([-0.5, -0.05, 0.0, 0.0, 0.05, 0.35, 0.5])  # noqa: E731  'Actual 2' manual read

    # ---- T-131 (phase 1) ----
    t = 0.0
    b.add("T-131", "STR", "STR", t, 0.12, None, None); t += 0.18
    sorb_dur = j(8.1, 0.4)
    b.add("T-131", "SORBITOL", "SORBITOL", t, sorb_dur, 1099.85, L["sorbitol_1"] if rng.random() > 0.15 else 558.5, bag(L["sorbitol_1"]), "Kg")
    t_sorb_end = t + sorb_dur
    t_agt = t_sorb_end + 0.05
    t = t_agt + 2.0
    for kg in L["sbc"]:
        d = j(1.0, 0.1); b.add("T-131", "SODIUM BICARBONATE-EXTRA FINE", "SODIUM BICARBONATE-EXTRA FINE", t, d, 13.0, kg, bag(kg), "Kg"); t += d + 0.05
    tim1 = j(15.03, 0.03); b.add("T-131", "TIM", "TIM", t, tim1, 900, 900, None, "Secs"); t += tim1
    b.add("T-131", "SPS", "SPS", t, 0, 40, 40, None, "%")
    t131_done = t
    # ---- T-135 (phase 2) ----
    t = 21.0 + rng.gauss(0, 3)
    b.add("T-135", "STR", "STR", t, 0.12, None, None); t += 0.2
    d = j(2.7, 0.2); b.add("T-135", "CP PURIFIED WATER", "CP PURIFIED WATER", t, d, 486.46, L["hot_water"], bag(L["hot_water"]), "Kg"); t += d
    t135_agt = t + 0.05; t += 0.1
    for kg in L["kno3"]:
        d = j(0.65, 0.1); b.add("T-135", "Potassium Nitrate", "Potassium Nitrate", t, d, 13.0, kg, bag(kg), "Kg"); t += d + 0.1
    d = j(5.03, 0.02); b.add("T-135", "TIM", "TIM", t, d, 300, 300, None, "Secs"); t += d + 0.8
    for kg in L["smfp"]:
        d = j(0.7, 0.2); b.add("T-135", "Sodium Monofluorophosphate", "Sodium Monofluorophosphate", t, d, 13.17, kg, bag(kg), "Kg"); t += d + 0.1
    d = j(0.6, 0.05); b.add("T-135", "Sodium Saccharin", "Sodium Saccharin", t, d, 14.04, L["saccharin"], bag(L["saccharin"]), "Kg"); t += d + 0.1
    d = j(5.03, 0.02); b.add("T-135", "TIM", "TIM", t, d, 300, 300, None, "Secs"); t += d + 1.5
    d = j(5.3, 0.3); b.add("T-135", "SORBITOL", "SORBITOL", t, d, 460.15, L["sorbitol_2"], bag(L["sorbitol_2"]), "Kg"); t += d + 0.5
    for kg in L["arginine"]:
        d = j(0.8, 0.2); b.add("T-135", "L-Arginine", "L-Arginine", t, d, 13.0, kg, bag(kg), "Kg"); t += d + 0.2
    d = j(10.03, 0.02); b.add("T-135", "TIM", "TIM", t, d, 600, 600, None, "Secs"); t += d
    b.add("T-135", "SPS", "SPS", t, 0, 20, 20, None, "%")
    t135_done = t
    # ---- T-133 phase 4 ----
    t133 = max(t131_done, t135_done) + j(1.5, 0.5)
    t = t133
    b.add("T-133", "STR", "STR", t, 0.12, None, None); t += 0.15
    xfr_d = j(4.5, 0.4)
    b.add("T-133", "Sorbitol Output", "Sorbitol Output", t, xfr_d, 1125.85, L["sorbitol_1"] + sum(L["sbc"]) - rng.uniform(0, 4), L["sorbitol_1"] + sum(L["sbc"]) + rng.uniform(-3, 9), "Kg")
    t_xfr = t
    b.add("T-133", "HEA", "HEA", t + 0.02, L["heating_run"], 52.0, 62.1 + rng.gauss(0, 0.15), None, "C")
    b.add("T-131", "AGT", "AGT", t_agt, (t + xfr_d) - t_agt, 80, 40, None, "%")
    b.add("T-131", "SPS", "SPS", t + xfr_d - 0.1, 0, 0, 0, None, "%")
    b.add("T-135", "AGT", "AGT", t135_agt, 0, 60, 20, None, "%")   # placeholder, fixed below
    t_wah_end = t_xfr + L["gate_time"]
    b.add("T-133", "WAH", "WAH", t + xfr_d + 0.1, t_wah_end - (t + xfr_d + 0.1), 52.5, L["preheat_gate"], None, "C")
    # ---- BD-110 phase 3 (timed back from the eductor start) ----
    t5 = t_wah_end + j(0.3, 0.1)      # VAC start
    t_educt = t5 + j(1.1, 0.1)
    bd0 = t_educt - L["hopper_dwell"] - 3.2
    b.add("BD-110", "STR", "STR", bd0, 0.12, None, None); tb = bd0 + 0.5
    for kg in L["cmc"]:
        d = j(0.95, 0.05); b.add("BD-110", "SODIUM CARBOXYMETHYL CELLULOSE", "SODIUM CARBOXYMETHYL CELLULOSE", tb, d, 13.0, kg, bag(kg), "Kg"); tb += d + 0.05
    d = j(1.0, 0.05); b.add("BD-110", "XANTHAN GUM", "XANTHAN GUM", tb, d, 10.4, L["xanthan"], bag(L["xanthan"]), "Kg")
    # ---- T-133 phase 5 ----
    vac_end = t5 + L["agd_run"] + j(0.6, 0.2)
    b.add("T-133", "VAC", "VAC", t5, vac_end - t5, -425, L["p5_vac"], None, "mmHg")
    b.add("T-133", "WAV", "WAV", t5 + 0.08, j(0.9, 0.1), -400, L["p5_wav"], None, "mmHg")
    agd_start = t_educt - 0.07
    agd_row = len(b.rows)
    b.add("T-133", "AGD", "AGD", agd_start, L["agd_run"], 50, 100, None, "%")
    b.add("T-133", "SPS", "SPS", agd_start + 0.03, 0, 60, 60, None, "%")
    gum_kg = sum(L["cmc"]) + L["xanthan"] + rng.uniform(0.3, 0.9)
    b.add("T-133", "Eductor Hopper Output", "Eductor Hopper Output", t_educt, j(12.7, 1.0), 36.4, gum_kg, 969.0, "Kg")
    slurry_kg = L["hot_water"] + sum(L["kno3"]) + sum(L["smfp"]) + L["saccharin"] + L["sorbitol_2"] + sum(L["arginine"]) - rng.uniform(0, 3)
    sl_d = j(15.5, 0.8)
    b.add("T-133", "Slurry Water Output", "Slurry Water Output", t_educt, sl_d, 1104.48, slurry_kg, slurry_kg + rng.uniform(20, 40), "Kg")
    b.rows[-1]  # noqa
    b.add("T-133", "SPD", "SPD", t_educt + 3.9, 0, 70, 70, None, "%")
    b.add("T-133", "SPD", "SPD", t_educt + 6.3, 0, 100, 100, None, "%")
    b.add("T-133", "SPS", "SPS", t_educt + 6.3, 0, 80, 80, None, "%")
    # ---- T-133 phase 6 ----
    t6 = t_educt + sl_d + 0.05
    d = j(2.03, 0.02); b.add("T-133", "TIM", "TIM", t6, d, 120, 120, None, "Secs"); t6 += d
    b.add("T-133", "VSP", "VSP", t6, 0, 0, 0, None, "mmHg"); b.add("T-133", "HSP", "HSP", t6, 0, 60, 60, None, "C")
    wah_d = j(0.12, 0.05) if L["cook_gate"] >= 60.2 else rng.uniform(2, 9)
    b.add("T-133", "WAH", "WAH", t6 + 0.03, wah_d, 62, L["cook_gate"], None, "C"); t6 += wah_d + 0.05
    b.add("T-133", "HSP", "HSP", t6, 0, 0, 0, None, "C")
    b.add("T-133", "TIM", "TIM", t6 + 0.03, L["cook_hold"], 1200, 1200, None, "Secs"); t6 += L["cook_hold"] + 0.03
    b.add("T-133", "SPD", "SPD", t6, 0, 0, 0, None, "%"); b.add("T-133", "SPS", "SPS", t6, 0, 20, 20, None, "%")
    # the disperser step record stays open until the cook ends (real batch: AGD ended 13 s after the cook timer)
    agd_end = t6 + 0.2
    b.rows[agd_row][6] = b.t0 + pd.Timedelta(minutes=agd_end); b.rows[agd_row][7] = round(agd_end - agd_start, 6)
    L["agd_run"] = agd_end - agd_start
    # ---- T-134 side prep (phase 7) ----
    t134 = t133 + 33 + rng.gauss(0, 4)
    b.add("T-134", "STR", "STR", t134, 0.13, None, None)
    b.add("T-134", "N-SILICATE", "N-SILICATE", t134 + 0.5, j(6.4, 0.5), 52.0, L["silicate"] + rng.uniform(-0.1, 0.35), bag(L["silicate"]), "Kg")
    # ---- T-133 phase 7 ----
    t7 = t6 + j(2.7, 1.0) if rng.random() > 0.08 else t6 + rng.uniform(8, 14)
    sil_d = j(0.57, 0.05)
    b.add("T-133", "Na Silicate Output", "Na Silicate Output", t7, sil_d, 52.0, L["silicate"], L["silicate"] + rng.choice([0, 0, 0.5, -0.5]), "Kg")
    b.add("T-133", "SPS", "SPS", t7 + sil_d, 0, 40, 40, None, "%")
    agd7 = j(4.9, 0.1); b.add("T-133", "AGD", "AGD", t7 + sil_d + 0.03, agd7, 100, L["agd7_pct"], None, "%")
    b.add("T-134", "CP PURIFIED WATER", "CP PURIFIED WATER", t7 + 1.1, j(0.65, 0.05), 26.0, L["flush"] + rng.uniform(-0.3, 0.3), 0.0, "Kg")
    b.add("T-133", "Na Silicate Output", "Na Silicate Output", t7 + 1.8, j(0.4, 0.05), 26.0, L["flush"], round(L["flush"] + 1.2), "Kg")
    t7m = t7 + 2.25; d = j(3.03, 0.02); b.add("T-133", "TIM", "TIM", t7m, d, 180, 180, None, "Secs")
    t7e = t7m + d
    b.add("T-133", "SPD", "SPD", t7e, 0, 0, 0, None, "%"); b.add("T-133", "SPS", "SPS", t7e, 0, 20, 20, None, "%")
    t133_end = t7e + j(2.7, 0.3)
    b.add("T-133", "SPS", "SPS", t133_end, 0, 0, 0, None, "%")
    b.add("T-133", "AGT", "AGT", t_xfr + xfr_d + 0.03, t133_end - 0.1 - (t_xfr + xfr_d + 0.03), 30, 20, None, "%")
    # fix T-135 AGT span (runs until the slurry has been transferred)
    for r in b.rows:
        if r[0] == "M3335" and r[2] == "AGT":
            r[6] = b.t0 + pd.Timedelta(minutes=t_educt + sl_d + 3.0); r[7] = round(t_educt + sl_d + 3.0 - t135_agt, 6)
    b.add("T-135", "SPS", "SPS", t_educt + sl_d + 3.0, 0, 0, 0, None, "%")
    # ---- other side preps ----
    ts = t133 + 1.5 + rng.gauss(0, 1)
    b.add("T-150", "STR", "STR", ts, 0.12, None, None); b.add("T-150", "Benzyl Alcohol", "Benzyl Alcohol", ts + 0.9, j(7.2, 0.5), 15.6, L["benzyl"], bag(L["benzyl"]), "Kg")
    ts = t133 + 4 + rng.gauss(0, 1)
    b.add("T-343", "STR", "STR", ts, 0.13, None, None); b.add("T-343", "SILICA-THICKENER", "SILICA-THICKENER", ts + 1.1, j(6.0, 0.4), 52.0, L["silica"], L["silica"], "Kg")
    ts = t133 + 18 + rng.gauss(0, 2)
    b.add("T-347", "STR", "STR", ts, 0.13, None, None); tt = ts + 0.2
    for kg in L["tio2"]:
        d = j(1.4, 0.6); b.add("T-347", "Titanium Dioxide", "Titanium Dioxide", tt, d, 13.0, kg, bag(kg), "Kg"); tt += d + 0.1
    ts = t133 + 22 + rng.gauss(0, 2)
    b.add("T-148", "STR", "STR", ts, 0.12, None, None); b.add("T-148", "Liquid SLS", "Liquid SLS", ts + 0.2, j(4.4, 0.3), 390.78, L["sls"], L["sls"], "Kg")
    ts = t133 + 31 + rng.gauss(0, 3)
    b.add("T-342", "STR", "STR", ts, 0.12, None, None)
    d = j(14.2, 1.5); b.add("T-342", "Precipitated Calcium Carbonate", "Precipitated Calcium Carbonate", ts + 0.2, d, 1092.0, L["pcc"], L["pcc"], "Kg")
    b.add("T-342", "Refined Natural Calcium Carbonate", "Refined Natural Calcium Carbonate", ts + 0.3 + d, j(17.6, 1.5), 1222.0, L["rncc"], L["rncc"] + 1.0, "Kg")
    ts = t133 + 38 + rng.gauss(0, 3)
    b.add("T-345", "STR", "STR", ts, 0.13, None, None)
    b.add("T-345", "CDC Fresh Mint Flavor", "CDC Fresh Mint Flavor", ts + 0.2, j(7.7, 0.5), 57.2, L["flavor"], bag(L["flavor"]), "Kg")
    # ---- T-153 phase 8 ----
    t8 = t133_end - 0.2
    b.add("T-153", "STR", "STR", t8, 0.12, None, None)
    wav_d = j(1.45, 0.3) if L["p8_wav"] <= -550 else rng.uniform(3, 9)
    xfr8 = t8 + 0.2 + wav_d + 0.05
    xfr8_d = j(7.6, 0.8)
    b.add("T-153", "WAV", "WAV", t8 + 0.2, wav_d, -550, L["p8_wav"], None, "mmHg")
    gel_in = (L["sorbitol_1"] + sum(L["sbc"]) + gum_kg + slurry_kg + L["silicate"] + L["flush"]) - L["gel_loss"]
    b.add("T-153", "Gel Output", "Gel Output", xfr8, xfr8_d, 2344.73, gel_in, gel_in - rng.uniform(10, 30), "Kg")
    t9 = xfr8 + xfr8_d + 0.25
    # ---- T-153 phase 9 ----
    b.add("T-153", "VSP", "VSP", t9, 0, -530, -530, None, "mmHg"); b.add("T-153", "WAV", "WAV", t9 + 0.03, j(0.05, 0.01), -525, L["p9_wavs"][0], None, "mmHg")
    sil_d = j(4.3, 0.5); b.add("T-153", "Silica Output", "Silica Output", t9 + 0.12, sil_d, 52.0, L["silica"] + rng.uniform(-0.5, 1.2), 36.0, "Kg"); t = t9 + 0.12 + sil_d + 0.03
    d = j(3.03, 0.02); b.add("T-153", "TIM", "TIM", t, d, 180, 180, None, "Secs"); t += d
    pcc_mixer = [L["pcc_splits"][0] + L["pcc_mixer_bias"] / 2, L["pcc_splits"][1] + L["pcc_mixer_bias"] / 2]
    for i in range(2):
        b.add("T-153", "VSP", "VSP", t, 0, -530, -530, None, "mmHg"); b.add("T-153", "WAV", "WAV", t + 0.03, j(0.05, 0.01), -525, L["p9_wavs"][i + 1], None, "mmHg")
        d = j(2.55, 0.3) if L["p9_wavs"][i + 1] <= -520 else rng.uniform(4, 8)
        b.add("T-153", "Chalk Output", "Chalk Output", t + 0.12, d, 550.0, pcc_mixer[i], pcc_mixer[i] + rng.uniform(-8, 12), "Kg"); t += 0.12 + d + 0.03
        d = j(2.05, 0.02); b.add("T-153", "TIM", "TIM", t, d, 120, 120, None, "Secs"); t += d
    t9_end = t
    # ---- phase 10 ----
    t = t9_end + L["tio2_queue"]
    b.add("T-153", "VSP", "VSP", t, 0, -550, -550, None, "mmHg"); b.add("T-153", "WAV", "WAV", t + 0.02, j(0.04, 0.01), -525, L["p10_wav"], None, "mmHg")
    d = j(1.27, 0.1); b.add("T-153", "TiO2 Hopper Output", "TiO2 Hopper Output", t + 0.1, d, 52.0, sum(L["tio2"]), 50.0, "Kg"); t += 0.1 + d + 0.02
    for k in range(2):
        b.add("T-153", "VSP", "VSP", t, 0, -450, -450, None, "mmHg"); b.add("T-153", "WAV", "WAV", t + 0.03, j(0.06, 0.02), -400, rng.uniform(-570, -405), None, "mmHg")
        b.add("T-347", "TIM", "TIM", t + 0.1, 0.15, 5, 5, None, "Secs"); t += 0.28
    d = j(1.05, 0.02); b.add("T-153", "TIM", "TIM", t + 0.2, d, 60, 60, None, "Secs"); t += 0.2 + d + 0.03
    # ---- phase 11 ----
    b.add("T-153", "WAC", "WAC", t, L["sls_wait"] if L["sls_wait"] > 0.3 else 0.12, 52.0, L["p11_temp"], None, "C"); t += max(L["sls_wait"], 0.12)
    b.add("T-153", "VSP", "VSP", t, 0, -530, -530, None, "mmHg"); b.add("T-153", "WAV", "WAV", t + 0.03, j(0.15, 0.05), -520, L["p11_wav"], None, "mmHg")
    d = j(1.9, 0.2); b.add("T-153", "SLS Output", "SLS Output", t + 0.2, d, 390.78, L["sls"] + rng.uniform(-0.2, 0.1), L["sls"] + rng.uniform(5, 20), "Kg"); t += 0.2 + d + 0.03
    d = j(3.05, 0.03); b.add("T-153", "TIM", "TIM", t, d, 180, 180, None, "Secs"); t += d
    # ---- phase 12 ----
    b.add("T-153", "VSP", "VSP", t, 0, -530, -530, None, "mmHg"); b.add("T-153", "WAV", "WAV", t + 0.03, j(0.04, 0.01), -520, L["p12_wav"], None, "mmHg")
    rncc_mixer = L["rncc"] - L["pcc_mixer_bias"] - rng.uniform(5, 30)
    d = j(3.8, 0.4); b.add("T-153", "Chalk Output", "Chalk Output", t + 0.1, d, 1214.0, rncc_mixer, rncc_mixer + rng.uniform(-5, 8), "Kg"); t += 0.1 + d + 0.03
    d = j(4.03, 0.02); b.add("T-153", "TIM", "TIM", t, d, 240, 240, None, "Secs"); t += d + 0.05
    # ---- phase 13 (+ flavour premix side op) ----
    fl0 = t - 35 - rng.uniform(0, 10)
    b.add("T-345", "Benzyl Alcohol Output", "Benzyl Alcohol Output", fl0, j(1.2, 0.1), 15.6, L["benzyl"] + 0.02, L["benzyl"] + 0.02, "Kg")
    b.add("T-345", "AGT", "AGT", fl0 + 1.3, j(3.35, 0.1), 80, 80, None, "%"); b.add("T-345", "TIM", "TIM", fl0 + 1.4, j(3.03, 0.02), 180, 180, None, "Secs")
    b.add("T-345", "SPS", "SPS", fl0 + 4.9, 0, 0, 0, None, "%")
    b.add("T-153", "WAC", "WAC", t, L["flavor_wait"] if L["flavor_wait"] > 0.3 else 0.1, 46.0, L["p13_temp"], None, "C"); t += max(L["flavor_wait"], 0.1)
    b.add("T-153", "VSP", "VSP", t, 0, -520, -520, None, "mmHg"); b.add("T-153", "WAV", "WAV", t + 0.03, j(0.05, 0.01), -510, L["p13_wav"], None, "mmHg")
    prem = L["flavor"] + L["benzyl"] + rng.uniform(-0.1, 0.1)
    d = j(2.45, 0.2); b.add("T-153", "Flavor A Output", "Flavor A Output", t + 0.1, d, 72.8, prem, round(prem - 3), "Kg"); t += 0.1 + d + 0.03
    d = j(3.03, 0.02); b.add("T-153", "TIM", "TIM", t, d, 180, 180, None, "Secs")
    # ---- phase 14 ----
    b.add("T-153", "VSP", "VSP", t + 1.05, 0, -700, -700, None, "mmHg")
    t += d
    b.add("T-153", "VSP", "VSP", t, 0, L["p14_vsp"], L["p14_vsp"], None, "mmHg")
    wd = j(0.15, 0.05) if L["p14_wav"] <= -695 else rng.uniform(1, 4)
    b.add("T-153", "WAV", "WAV", t + 0.03, wd, -695, L["p14_wav"], None, "mmHg"); t += 0.03 + wd + 0.03
    b.add("T-153", "TIM", "TIM", t, L["p14_hold"], 600, 600, None, "Secs"); t += L["p14_hold"] + 0.03
    t14_end = t
    lab = labels_for(s)
    d = j(4.6, 0.6); b.add("T-153", "PHC", "PHC", t, d, 9.65, lab["ph"], None, "pH"); t += d + 0.03
    d = j(0.13, 0.02); b.add("T-153", "SPG", "SPG", t, d, 1.62, lab["sg"], None, "gm/cc"); t += d + 0.2
    drop_kg = sum([L["sorbitol_1"], sum(L["sbc"]), L["hot_water"], sum(L["kno3"]), sum(L["smfp"]), L["saccharin"], L["sorbitol_2"],
                   sum(L["arginine"]), gum_kg, L["silicate"], L["flush"], L["silica"], L["pcc"], sum(L["tio2"]), L["sls"], L["rncc"], prem]) - L["gel_loss"] - L["drop_loss"]
    dd = j(6.5, 0.5); b.add("T-141", "CDC (Batch Drop)", "CDC (Batch Drop)", t, dd, 5200.0, drop_kg, drop_kg + rng.uniform(5, 15), "Kg")
    b.add("T-153", "CNF", "CNF", t + dd + 0.1, 0, None, None)
    # long-running phase-8 drive / vacuum / cooling records
    b.add("T-153", "VAC", "VAC", t8 + 0.15, t14_end - (t8 + 0.15), -575, L["p8_vac"], None, "mmHg")
    for code, tgt, act in (("AGT", 100, 100), ("SCR", 100, 100), ("HOM", 100, 100)):
        b.add("T-153", code, code, xfr8 + xfr8_d + 0.05, t14_end + 0.2 - (xfr8 + xfr8_d + 0.05), tgt, act, None, "%")
    b.add("T-153", "COL", "COL", xfr8 + xfr8_d + 0.25, t14_end - (xfr8 + xfr8_d + 0.25), 40, 40 + abs(rng.gauss(0.3, 0.3)), None, "C")

    df = b.frame()
    meta = dict(batch_id=batch_id, lot=lot, train="INOCM3", seed=seed, flags=sorted(set(s.flags)), **lab,
                latent={k: (v if not isinstance(v, list) else [round(x, 3) for x in v]) for k, v in L.items()})
    return df, meta


def truncate_at_phase(df: pd.DataFrame, k: int, mapped_phase: pd.Series) -> pd.DataFrame:
    """Keep records that had STARTED by the end of phase k (records still running get a blank end time)."""
    end_k = pd.to_datetime(df.loc[mapped_phase == k, "End Time"]).max()
    out = df[pd.to_datetime(df["Start Time"]) <= end_k].copy()
    running = pd.to_datetime(out["End Time"]) > end_k
    out.loc[running, ["End Time", "Duration (min)"]] = [None, None]
    # future-phase quality checks must never leak
    out = out[~out["Procedure (Phase/Material)"].isin(["PHC", "SPG", "CNF"]) | (mapped_phase.loc[out.index] <= k)]
    return out


def write_batch_xlsx(df: pd.DataFrame, batch_id: str, lot: str, train: str = "INOCM3") -> bytes:
    bio = io.BytesIO()
    with pd.ExcelWriter(bio, engine="openpyxl") as xw:
        sheet = f"Batch_{batch_id}_Timings"
        df.to_excel(xw, sheet_name=sheet, index=False, startrow=1)
        xw.sheets[sheet].cell(1, 1).value = f"CDC — Full Phase Timeline — Batch {batch_id} (Train {train}, Lot {lot})"
    return bio.getvalue()


def generate_history(n_batches: int, out_dir: pathlib.Path, seed0: int = 1000, start="2026-03-02 06:00:00",
                     interval_h=(4.5, 9.0), csv_every: int = 7) -> pd.DataFrame:
    """Write n synthetic batches (xlsx, every csv_every-th as csv) + a manifest with the synthetic labels/flags."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed0)
    t = pd.Timestamp(start)
    manifest = []
    for i in range(n_batches):
        bid = f"{4000 + i:05d}"
        lot = f"6{rng.randint(100, 299)}IN{rng.randint(10, 99)}{rng.choice('ABC')}"
        df, meta = build_batch(seed0 + i, bid, t, lot)
        if csv_every and i % csv_every == csv_every - 1:
            path = out_dir / f"batch_{bid}.csv"
            df.insert(0, "Batch ID", bid)
            df.to_csv(path, index=False)
        else:
            path = out_dir / f"batch_{bid}.xlsx"
            path.write_bytes(write_batch_xlsx(df, bid, lot))
        meta["file"] = path.name; meta["start_time"] = str(t)
        manifest.append(meta)
        t += pd.Timedelta(hours=rng.uniform(*interval_h))
    man = pd.DataFrame([{k: v for k, v in m.items() if k != "latent"} for m in manifest])
    man.to_csv(out_dir / "_SYNTHETIC_MANIFEST.csv", index=False)
    (out_dir / "_SYNTHETIC_LABEL_MODEL.json").write_text(json.dumps({"LABEL_MODEL": LABEL_MODEL, "ANOMALY_RATES": ANOMALY_RATES}, indent=2))
    (out_dir / "README_SYNTHETIC.txt").write_text(
        "SYNTHETIC DEMONSTRATION DATA - generated by cdc_twin/synth.py.\n"
        "These are NOT plant records. Layout matches the MES export of real batch 04267. Labels (pH, SG) come from the\n"
        "LABEL_MODEL in _SYNTHETIC_LABEL_MODEL.json; only the +0.082 pH/kg silicate term and SG = rho_ideal*(1-eps_air)\n"
        "are documented relations, every other coefficient is an assumption used to give documented directions a magnitude.\n")
    return man


def zip_dir(src: pathlib.Path, zip_path: pathlib.Path, pattern="*", exclude_prefix="_"):
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.glob(pattern)):
            if p.is_file() and not p.name.startswith(exclude_prefix):
                zf.write(p, p.name)

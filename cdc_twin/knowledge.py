"""
CDC (Colgate Dental Care) 5,200 kg batch - process knowledge base.

Every number in this module is traced to one of the attached source documents:

  [PDF]   CDC - Process Recipe.pdf (Chemical Engineering & Rheology Technical Briefing)
  [PFD]   CDC_14_Phases_PFD.xlsx   (sheets Phase-1 .. Phase-14, 'All Phase')
  [CRIT]  CDC_Phases_Criticality.xlsx (sheets Phase-1 .. Phase-14, 'Interlocks', 'Features', 'Anomaly Score')
  [PBD]   CDC_PHASE_BREAKDOWN.xlsx  (sheets CDC_PHASE_BREAKDOWN, Batch_Recipe, Phase_Code_Legend, Batch_04267_Timings)
  [GB]    Golden_Batch_Data.xlsx    (sheets: capability data, Mass Balance, Colgate Report)
  [DRAW]  CDC_PFD.drawio.html       (equipment tags and material routing)

Phase numbering
---------------
Three numbering conventions exist in the sources.  This project uses the ISA-88 numbering shared by
[PFD], [CRIT] and [PBD] (3 of 4 documents, and the one that matches the MES operation names).
The [PDF] uses a different split (its Phase 4/5 = our Phase 4; its 6->5, 7->6, 8->7, 9->8,
10+11->9, 12->10+11, 13->12+13, 14->14).  See PDF_TO_ISA88 below and docs/PHASE_MAP.md.

Nothing here is invented: where a source gives no number (e.g. SLS liquid density), the item is
marked ASSUMPTION/CALIBRATED and explained.
"""
from __future__ import annotations

# ----------------------------------------------------------------------------------------------
# Critical quality attributes (CQAs)
# ----------------------------------------------------------------------------------------------
CQA = {
    "ph": {
        "name": "Final pH",
        "release_spec": (9.00, 10.30),        # [PDF] 3.1, [PFD] Phase-14 KPP, [CRIT] Phase-14
        "nominal": 9.65,                      # [PFD] Phase-14 KPP / MES target; [PDF] quotes 9.68 nominal
        "nominal_alt": 9.68,                  # [PDF] 3.1 "Nominal: 9.68"
        "lock_phase": 7,                      # [PDF] 3.1 "Phase 8 (silicate) locks pH" == ISA-88 Phase 7
        "lock_uncertainty": 0.07,             # [PDF] 4.3 "Phase 8 locks the chemical equilibrium (+/-0.07 pH units)"
        "unit": "pH",
    },
    "sg": {
        "name": "Final Specific Gravity",
        "release_spec": (1.550, 1.650),       # [PFD] Phase-14 KPP 'In-Process SpGr' & [CRIT] Phase-14 (MES release limits)
        "qa_spec": (1.580, 1.660),            # [PDF] 3.2 "Target 1.580-1.660"; 1.580 = "CRITICAL QA LOWER SPEC LIMIT"
        "nominal": 1.620,                     # [PDF] 3.2, [PFD] Phase-14
        "production_center_tol": 0.0035,      # [PDF] "Target Production Center (1.6200 +/- 0.0035)"
        "rho_ideal_range": (1.6185, 1.6215),  # [PDF] 3.2 theoretical air-free density
        "lock_phase": 14,                     # [PDF] 3.2 "Locked at Phase 14 Deep Vacuum"
        "unit": "g/cc",
        "spec_note": ("[PDF] gives 1.580-1.660 and [PFD]/[CRIT] give 1.550-1.650. The project treats a value "
                      "as in-spec only if it satisfies BOTH (1.580-1.650) and reports which limit is breached."),
    },
}

# ----------------------------------------------------------------------------------------------
# Documented physical constants used by the physics-informed estimators
# ----------------------------------------------------------------------------------------------
# True densities, kg/m3  [PDF] 3.2
DENSITY = {
    "chalk": 2710.0,            # PCC and RNCC
    "tio2": 4230.0,
    "sorbitol70": 1290.0,
    "water_actives": 1000.0,    # [PDF] gives 1,000-1,050; lower bound used, see CALIBRATION below
    "silica": 2100.0,
    "air": 1.2,                 # [PDF] "rho_air ~ 0.0012 g/cm3 is negligible"
}
# Effective density of the components the sources do not quantify individually (dissolved salts,
# L-arginine, gums, sodium silicate solution, liquid SLS, flavour oil, benzyl alcohol).  CALIBRATED so
# that the nominal recipe reproduces the documented air-free density (1.6200 g/cc mid-point of the
# [PDF] 1.6185-1.6215 range).  This is a calibration, not a measurement - see physics.py.
DENSITY_OTHER_CALIBRATED = 1199.7

# pH sensitivity to sodium silicate (the only quantified pH sensitivity in the sources)
PH_SENSITIVITY_SILICATE_PER_KG = 0.082     # [PFD] Phase-7 KPP and 'All Phase' note 2 (-0.082 pH per kg lost)
PH_LOCK_UNCERTAINTY = 0.07                  # [PDF] 4.3

# Entrained-air sensitivity  [PDF] 3.2:  SG = rho_ideal*(1-eps_air); 0.6 vol% air -> -0.010 g/cc; 2.5% -> 1.579
SG_AIR_EXAMPLES = {0.006: -0.010, 0.025: 1.579}

# ----------------------------------------------------------------------------------------------
# Equipment (tags from [DRAW], [PBD], [PFD]).  Train 1 tags T-1xx; Train 3 MES codes M33xx / T-3xx.
# ----------------------------------------------------------------------------------------------
EQUIPMENT = {
    "T-131": {"name": "Sorbitol Weigh Tank", "mes": "M3331", "alt": ["T-331"], "role": "feed", "stage": "I"},
    "T-135": {"name": "DI Water Weigh Tank", "mes": "M3335", "alt": ["T-335"], "role": "feed", "stage": "I"},
    "BD-110": {"name": "Bag Dump Hopper", "mes": "M3310", "alt": ["BD-330"], "role": "feed", "stage": "I"},
    "T-133": {"name": "Gel Kettle (3,000 L)", "mes": "M3333", "alt": ["T-333"], "role": "reactor", "stage": "II"},
    "T-134": {"name": "NaOH / Na-Silicate Tank", "mes": "M3334", "alt": ["T-334", "TT-134"], "role": "feed", "stage": "II"},
    "T-153": {"name": "Liyuan Main Vacuum Mixer", "mes": "M3353", "alt": ["T-353"], "role": "mixer", "stage": "III-V"},
    "T-343": {"name": "Abrasive Silica Tank", "mes": "M3343", "alt": ["T-143"], "role": "feed", "stage": "III"},
    "T-342": {"name": "Abrasive Powder Tank (PCC/RNCC)", "mes": "M3342", "alt": ["T-142"], "role": "feed", "stage": "III-IV"},
    "T-347": {"name": "TiO2 Weigh Hopper", "mes": "M3347", "alt": ["T-147"], "role": "feed", "stage": "III"},
    "T-148": {"name": "Liquid SLS Weigh Tank", "mes": "M3348", "alt": ["T-348"], "role": "feed", "stage": "IV"},
    "T-150": {"name": "Benzyl Alcohol Weigh Tank", "mes": "M3350", "alt": ["T-350"], "role": "feed", "stage": "IV"},
    "T-345": {"name": "Flavor Weigh Tank", "mes": "M3345", "alt": ["T-145"], "role": "feed", "stage": "IV"},
    "T-141": {"name": "Drop Tank", "mes": "M3341", "alt": ["T-341"], "role": "drop", "stage": "V"},
}
# unit-code suffix -> equipment key (M3331 / T-331 / T-131 all end in '31')
UNIT_SUFFIX = {"31": "T-131", "35": "T-135", "10": "BD-110", "33": "T-133", "34": "T-134", "53": "T-153",
               "43": "T-343", "42": "T-342", "47": "T-347", "48": "T-148", "50": "T-150", "45": "T-345", "41": "T-141"}
UNIT_NAME_HINTS = [("sorbitol", "T-131"), ("water", "T-135"), ("bag dump", "BD-110"), ("hopper bd", "BD-110"),
                   ("gel", "T-133"), ("naoh", "T-134"), ("silicate", "T-134"), ("liyuan", "T-153"), ("mixer", "T-153"),
                   ("silica", "T-343"), ("calcium", "T-342"), ("pcc", "T-342"), ("rncc", "T-342"), ("tio2", "T-347"),
                   ("sls", "T-148"), ("benzyl", "T-150"), ("flavor", "T-345"), ("flavour", "T-345"), ("drop", "T-141")]

# Phase codes [PBD] Phase_Code_Legend
PHASE_CODES = {
    "STR": "Tank start / initialize", "AGT": "Agitation", "TIM": "Timer hold", "SPS": "Speed set (standard)",
    "SPD": "Speed set (disperser)", "HEA": "Heating", "WAH": "Wait-for-heat", "VAC": "Vacuum draw",
    "WAV": "Wait-for-vacuum", "AGD": "High-shear disperser run", "COL": "Cooling", "SCR": "Scraper", "HOM": "Homogenizer",
    "WAC": "Wait-for-cool", "PHC": "pH check", "SPG": "Specific gravity check", "CNF": "Confirm", "VSP": "Vacuum setpoint",
    "HSP": "Heat setpoint", "CSP": "Cool setpoint", "SPA": "Speed auto", "SPH": "Speed high", "LOT": "Lot assignment",
    "ADD": "Material charging", "XFR": "Material transfer", "MAN": "Manual addition",
}

# ----------------------------------------------------------------------------------------------
# Recipe materials  (targets and capability bands)
# Band source: [PFD] KPP 'Operating Band' unless noted; 'cap' = [GB] capability sheet CAPABILITY min/max when present.
# density_group -> DENSITY key or 'other'
# ----------------------------------------------------------------------------------------------
MATERIALS = [
    # key, display, phase, charge unit, target kg, band(min,max), density_group, MES material names, pH/SG role
    dict(key="sorbitol_1", name="Sorbitol 70% (1st charge)", phase=1, unit="T-131", target=1099.85, band=(1098.8, 1100.9),
         cap=(1098.13, 1101.57), density="sorbitol70", mes=["SORBITOL"], role="bulk humectant; sets polyol ratio"),
    dict(key="sbc", name="Sodium Bicarbonate (SBC)", phase=1, unit="T-131", target=26.0, band=(22.3, 29.7), per_bag=13.0,
         bags=2, density="other", mes=["SODIUM BICARBONATE-EXTRA FINE", "SODIUM BICARBONATE"], role="pH buffer (HCO3-)"),
    dict(key="hot_water", name="Purified hot water 82C", phase=2, unit="T-135", target=486.46, band=(485.1, 487.8),
         cap=(484.68, 488.24), density="water_actives", mes=["CP PURIFIED WATER"], role="aqueous solvent"),
    dict(key="kno3", name="Potassium Nitrate", phase=2, unit="T-135", target=26.0, band=(25.5, 26.5), per_bag=13.0, bags=2,
         density="other", mes=["Potassium Nitrate", "POTASSIUM NITRATE"], role="desensitizing active"),
    dict(key="smfp", name="Sodium Monofluorophosphate (SMFP)", phase=2, unit="T-135", target=39.51, band=(39.2, 39.8),
         per_bag=13.17, bags=3, density="other", mes=["Sodium Monofluorophosphate", "SODIUM MONOFLUOROPHOSPHATE"],
         role="fluoride active; acid-hydrolysis risk if pH<9"),
    dict(key="saccharin", name="Sodium Saccharin", phase=2, unit="T-135", target=14.04, band=(13.9, 14.2), density="other",
         mes=["Sodium Saccharin", "SODIUM SACCHARIN"], role="sweetener"),
    dict(key="sorbitol_2", name="Sorbitol 70% (2nd charge)", phase=2, unit="T-135", target=460.15, band=(458.0, 462.0),
         cap=(458.65, 461.65), density="sorbitol70", mes=["SORBITOL"], role="viscosity modifier"),
    dict(key="arginine", name="L-Arginine", phase=2, unit="T-135", target=78.0, band=(77.5, 78.5), per_bag=13.0, bags=6,
         density="other", mes=["L-Arginine", "L-ARGININE"], role="alkaline buffer (pKa 12.48)"),
    dict(key="cmc", name="Na-CMC", phase=3, unit="BD-110", target=26.0, band=(25.8, 26.2), per_bag=13.0, bags=2,
         density="other", mes=["SODIUM CARBOXYMETHYL CELLULOSE", "SODIUM CARBOXYMETHY CELLULOSE", "CMC"], role="binder/thickener"),
    dict(key="xanthan", name="Xanthan Gum", phase=3, unit="BD-110", target=10.4, band=(10.2, 10.55), density="other",
         mes=["XANTHAN GUM"], role="rheology modifier"),
    dict(key="na_silicate", name="Sodium Silicate", phase=7, unit="T-134", target=52.0, band=(50.6, 53.4), cap=(50.74, 53.26),
         density="other", mes=["N-SILICATE", "Na Silicate Output", "NA SILICATE"], role="PRIMARY pH LEVER (+0.082 pH/kg)"),
    dict(key="water_flush", name="Purified water flush", phase=7, unit="T-134", target=26.0, band=(24.4, 27.6), cap=(24.7, 27.3),
         density="water_actives", mes=["CP PURIFIED WATER (flush)", "Na Silicate Output (flush)"], role="line flush; incomplete -> low pH"),
    dict(key="silica", name="Thickener silica", phase=9, unit="T-343", target=52.0, band=(49.3, 54.7), cap=(49.81, 54.19),
         density="silica", mes=["SILICA-THICKENER", "Silica Output", "SILICA THICKENER"], role="viscosity-building abrasive"),
    dict(key="pcc", name="Precipitated Calcium Carbonate (PCC)", phase=9, unit="T-342", target=1092.0, band=(1079.0, 1105.0),
         cap=(1084.7, 1099.3), splits=2, split_target=546.0, split_band=(535.0, 555.0), density="chalk",
         mes=["Precipitated Calcium Carbonate", "Chalk Output", "Chalk Output(PCC)"], role="primary abrasive; 21% of batch; SG driver"),
    dict(key="tio2", name="Titanium Dioxide", phase=10, unit="T-347", target=52.0, band=(51.5, 52.5), per_bag=13.0, bags=4,
         density="tio2", mes=["Titanium Dioxide", "TiO2 Hopper Output", "TITANIUM DIOXIDE"], role="opacifier; inert"),
    dict(key="sls", name="Liquid SLS", phase=11, unit="T-148", target=390.78, band=(390.1, 391.4), cap=(390.18, 391.38),
         density="other", mes=["Liquid SLS", "SLS Output", "LIQUID SLS"], role="surfactant; foam/air stabiliser"),
    dict(key="rncc", name="Refined Natural Calcium Carbonate (RNCC)", phase=12, unit="T-342", target=1222.0,
         band=(1209.6, 1234.4), cap=(1204.3, 1239.7), mes_target_alt=1214.0, density="chalk",
         mes=["Refined Natural Calcium Carbonate", "Chalk Output(RNCC)", "REFINED NATURAL CALCIUM CARBONATE"],
         role="largest single charge (23%); SG driver"),
    dict(key="flavor", name="CDC Fresh Mint Flavor", phase=13, unit="T-345", target=57.2, band=(48.2, 66.2), cap=(57.03, 57.37),
         density="other", mes=["CDC Fresh Mint Flavor", "FLAVOR"], role="volatile aroma"),
    dict(key="benzyl", name="Benzyl Alcohol", phase=13, unit="T-150", target=15.6, band=(15.1, 16.1), cap=(15.24, 15.96),
         density="other", mes=["Benzyl Alcohol", "Benzyl Alcohol Output", "BENZYL ALCOHOL"], role="preservative"),
    dict(key="flavor_premix", name="Flavor premix (flavor + benzyl)", phase=13, unit="T-345", target=72.8, band=(71.5, 74.0),
         density="other", mes=["Flavor A Output", "Flavor Output"], role="premix transferred to mixer", derived=True),
]
MATERIAL_BY_KEY = {m["key"]: m for m in MATERIALS}

# Intermediate transfer streams  [PBD] CDC_PHASE_BREAKDOWN & Mass Balance
TRANSFERS = {
    "sorbitol_slurry": dict(name="Sorbitol/SBC slurry T-131 -> T-133", phase=4, target=1125.85, band=(1120.0, 1132.0),
                            mes=["Sorbitol Output"]),
    "gum_induction": dict(name="Dry gums via eductor BD-110 -> T-133", phase=5, target=36.4, band=(34.6, 38.2),
                          mes=["Eductor Hopper Output"]),
    "water_slurry": dict(name="Hot water/active slurry T-135 -> T-133", phase=5, target=1104.48, band=(1100.0, 1109.0),
                         mes=["Slurry Water Output", "Water Slurry Output", "Water Slurry"]),
    "gel_transfer": dict(name="Cooked gel T-133 -> T-153 (vacuum)", phase=8, target=2344.73, band=(2335.0, 2354.0),
                         mes=["Gel Output"]),
    "batch_drop": dict(name="Finished paste T-153 -> T-141", phase=14, target=5200.0, band=(5180.0, 5220.0),
                       mes=["CDC (Batch Drop)", "CDC", "Transfer Cream", "Batch Drop"]),
}

# ----------------------------------------------------------------------------------------------
# The 14 phases (ISA-88 numbering).  dur_target from [PFD] 'All Phase'; dur_band from [CRIT] Phase Duration rows.
# kpp: list of (name, target, min, max, unit, criticality, source)
# ----------------------------------------------------------------------------------------------
PHASES = [
    dict(n=1, name="Sorbitol Slurry Preparation", stage="I", unit="T-131", dur_target=25, dur_band=(20, 35),
         materials=["sorbitol_1", "sbc"], operation="SORBITOL SLURRY",
         expected="Bulk sorbitol metered, 2 x 13 kg SBC hand-added, 15 min low-shear dissolution; ambient, atmospheric.",
         kpp=[("Dissolution time", 900, 850, 950, "s", "M", "[PFD] Phase-1"),
              ("Agitator ramp", "80->40", 40, 80, "%", "M", "[PFD] Phase-1"),
              ("Batch temperature", 25, 20, 35, "C", "L", "[PFD] Phase-1")],
         interlocks=["IF SBC mixing timer < 720 s (12 min) THEN block transfer to T-133 [PFD] / flag 'SBC dissolution risk' [CRIT]",
                     "IF sorbitol charge outside 1094.0-1105.7 kg THEN flag high risk of mass-balance/SG deviation [CRIT]"],
         ph_risk="Medium - NaHCO3 is a baseline alkalinity buffer; incomplete dissolution understates buffering [CRIT]",
         sg_risk="Low - undissolved SBC can off-gas CO2 at the silicate step creating micro-bubbles [CRIT]"),
    dict(n=2, name="DI Hot Water Active Dissolution", stage="I", unit="T-135", dur_target=38, dur_band=(32, 48),
         materials=["hot_water", "kno3", "smfp", "saccharin", "sorbitol_2", "arginine"], operation="HOT WATER SLURRY",
         expected="82C purified water; sequential dissolution of KNO3 (5 min), SMFP+saccharin (5 min), 2nd sorbitol, L-arginine (10 min).",
         kpp=[("Hot water temperature", 82, 78, 86, "C", "H", "[PFD] Phase-2 (NOT logged in the MES step export)"),
              ("Dissolution timers", "300+300+600", 1200, None, "s", "H", "[PFD] Phase-2"),
              ("Agitator", "60->20", 20, 80, "%", "M", "[PFD] Phase-2")],
         interlocks=["G1/Rule 1: IF hot water supply temp < 78C THEN lock out salt dosing [PFD]",
                     "IF any active charge outside band AND phase duration < target THEN flag under-dissolved active [CRIT]"],
         ph_risk="High - SMFP/saccharin/arginine dissolution completeness governs the buffer the final pH measures [CRIT]",
         sg_risk="Medium - this tank's final weight sets the water content of the whole batch [CRIT]"),
    dict(n=3, name="Gum Premix Dosing", stage="I", unit="BD-110", dur_target=3, dur_band=(2, 6),
         materials=["cmc", "xanthan"], operation="GUM DOSING",
         expected="Dry CMC (2 x 13 kg) and xanthan (10.4 kg) staged in the bag-dump hopper; dwell <= 15 min.",
         kpp=[("Total gum mass", 36.4, 36.0, 36.75, "kg", "H", "[PFD] Phase-3"),
              ("Hopper dwell time", 15, 2, 15, "min", "M", "[PFD] Phase-3")],
         interlocks=["IF hopper dwell > 15 min before eductor transfer THEN flag moisture pickup risk [PFD][CRIT]",
                     "IF CMC or xanthan outside band THEN cascade 'reduced viscosity risk' to Phase 6 [CRIT]"],
         ph_risk="Negligible [CRIT]", sg_risk="Negligible [CRIT]"),
    dict(n=4, name="Gel Kettle Charge & Pre-Heat (->52C)", stage="II", unit="T-133", dur_target=38, dur_band=(28, 55),
         materials=[], transfers=["sorbitol_slurry"], operation="GEL PREPARATION",
         expected="Sorbitol/SBC slurry transferred to T-133; steam jacket 1.5-2.0 bar ramps slurry to 52.5C; anchor 30->20 %.",
         kpp=[("Pre-heat setpoint", 52.5, 50.5, 55.0, "C", "H", "[PFD] Phase-4"),
              ("Pre-heat interlock WAH", 52.0, 52.0, 55.0, "C", "Critical(G1)", "[PFD] Phase-4"),
              ("Jacket steam pressure", 1.75, 1.5, 2.0, "bar", "M", "[PFD] Phase-4 (NOT in MES export)"),
              ("Anchor speed", "30->20", 20, 40, "%", "M", "[PFD] Phase-4")],
         interlocks=["G1: IF batch temperature entering Phase 5 < 52.0C THEN block disperser start and gum induction [PFD][CRIT]",
                     "IF phase duration > 46 min THEN flag heating-rate deviation (steam trap / jacket fouling) [CRIT]"],
         ph_risk="Low-Medium (indirect via thermal history) [CRIT]", sg_risk="Low [CRIT]"),
    dict(n=5, name="Vacuum Gum Induction & Active Slurry Transfer", stage="II", unit="T-133", dur_target=40, dur_band=(34, 50),
         materials=[], transfers=["gum_induction", "water_slurry"], operation="GUM WTR XFR",
         expected="Kettle vacuum -425 mmHg (gate -400); gums educted sub-surface at 1,440 RPM disperser; hot active slurry co-transferred; disperser 50->70->100 %.",
         kpp=[("Kettle vacuum pull", -425, -450, -400, "mmHg", "H", "[PFD] Phase-5"),
              ("Vacuum interlock WAV", -400, -450, -400, "mmHg", "Critical", "[PFD] Phase-5"),
              ("Disperser run time", 2400, 2040, 3000, "s", "H", "[PFD] Phase-5"),
              ("Disperser speed", "50->100", 50, 100, "%", "H", "[PFD] Phase-5"),
              ("Slurry temperature", "52.5->58", 52.0, 58.0, "C", "M", "[PFD] Phase-5")],
         interlocks=["IF vacuum weaker than -400 mmHg THEN disperser limited to 70 % [PFD][CRIT]",
                     "IF disperser run time > 47 min THEN flag extended-shear risk [CRIT]"],
         ph_risk="Medium - fish-eyes trap active solution unevenly [CRIT]",
         sg_risk="High - first point where air can be whipped in (weak vacuum + high disperser) [CRIT]"),
    dict(n=6, name="Gel Cooking (60-62C hold)", stage="II", unit="T-133", dur_target=23, dur_band=(18, 25),
         materials=[], operation="GEL COOKING",
         expected="2 min vacuum de-aeration, vent to 0 mmHg, steam HSP 60C, WAH 62C, 1,200 s cook hold at anchor 20 %, disperser OFF.",
         kpp=[("Cooking gate WAH", 62, 60.0, 65.0, "C", "Critical", "[PFD] Phase-6 (min observed 59.44 [GB])"),
              ("Cooking hold timer", 1200, 1080, 1500, "s", "Critical", "[PFD] Phase-6"),
              ("Cooking HSP", 60, 58, 62, "C", "H", "[PFD] Phase-6"),
              ("Vessel vacuum", 0, 0, 0, "mmHg", "M", "[PFD] Phase-6"),
              ("Anchor", 20, 18, 25, "%", "M", "[PFD] Phase-6"),
              ("Disperser", 0, 0, 0, "%", "Critical", "[PFD] Phase-6")],
         interlocks=["Cook timer does not decrement until TT-133 >= 60.0C [PFD][CRIT]",
                     "Disperser must be 0 % during the cook (shear tears hydrated chains) [PFD]"],
         ph_risk="High - incomplete hydration is the leading hypothesised root cause of post-release pH drift [CRIT]",
         sg_risk="Medium - atmospheric pass-through of any Phase-5 air [CRIT]"),
    dict(n=7, name="Na-Silicate Incorporation & Water Flush", stage="II", unit="T-133", dur_target=9, dur_band=(6, 15),
         materials=["na_silicate", "water_flush"], operation="N-Sil to GEL / WATER FLUSH",
         expected="52.0 kg sodium silicate under disperser 100 % for 280 s, then 26 kg purified water flush and 180 s mix. pH LOCK.",
         kpp=[("Na-silicate charge", 52.0, 50.6, 53.4, "kg", "Critical", "[PFD] Phase-7 (+0.082 pH/kg)"),
              ("Water flush", 26.0, 24.4, 27.6, "kg", "H", "[PFD] Phase-7"),
              ("Disperser speed", 100, 90, 100, "%", "Critical", "[PFD] Phase-7"),
              ("Disperser hold", 280, 260, 320, "s", "H", "[PFD] Phase-7"),
              ("Flush mix timer", 180, 160, 200, "s", "M", "[PFD] Phase-7"),
              ("Final gel net mass", 2344.73, 2335.0, 2354.0, "kg", "H", "[PFD] Phase-7")],
         interlocks=["IF silicate delivery < 50.6 or > 53.4 kg THEN critical quality alarm; block Phase 8 until QA approval [PFD][CRIT]",
                     "IF disperser not 100 % for the full incorporation window THEN flag localized pH streak risk [CRIT]"],
         ph_risk="High - the direct, final alkalinity-setting step [CRIT]", sg_risk="Low-Medium [CRIT]"),
    dict(n=8, name="Gel Transfer to Liyuan Mixer - Vacuum Pull & Cooling Init", stage="III", unit="T-153", dur_target=58,
         dur_band=(45, 70), materials=[], transfers=["gel_transfer"], operation="GEL TRANSFER",
         expected="Mixer vacuum -575 mmHg (gate -550), 2,345 kg hot gel vacuum-transferred, agitator/scraper/homogenizer 100 %, jacket cooling toward 40C.",
         kpp=[("Main vacuum pull", -575, -600, -530, "mmHg", "Critical", "[PFD] Phase-8"),
              ("Transfer gate WAV", -550, -560, -540, "mmHg", "Critical(G2)", "[PFD] Phase-8"),
              ("Cooling setpoint", 40, 38, 43, "C", "M", "[PFD] Phase-8"),
              ("Planetary agitator", 100, 90, 100, "%", "H", "[PFD] Phase-8"),
              ("Scraper", 100, 90, 100, "%", "H", "[PFD] Phase-8"),
              ("Homogenizer", 100, 70, 100, "%", "H", "[PFD] Phase-8"),
              ("Phase duration", 3000, 2700, 3600, "s", "H", "[PFD] Phase-8")],
         interlocks=["G2: IF mixer vacuum fails to reach -550 mmHg THEN block gel transfer and all powder phases 9-13 [PFD][CRIT]",
                     "IF vacuum deeper than -650 mmHg while batch > 58C THEN flag flash-boil risk [CRIT]"],
         ph_risk="Low-Medium [CRIT]", sg_risk="High - baseline vacuum integrity for every downstream de-aeration [CRIT]"),
    dict(n=9, name="Primary Abrasive Induction (Silica + PCC x2)", stage="III", unit="T-153", dur_target=16, dur_band=(12, 22),
         materials=["silica", "pcc"], operation="SILICA TO LIYUAN / CHALK TO LIYUAN",
         expected="Silica (52 kg) then PCC in two 546 kg splits at -530/-525 mmHg with 180/120/120 s dispersion holds.",
         kpp=[("Induction vacuum", -530, -535, -525, "mmHg", "H", "[PFD] Phase-9"),
              ("Silica dispersion", 180, 160, 200, "s", "M", "[PFD] Phase-9"),
              ("PCC split dose", 546, 535, 555, "kg", "H", "[PFD] Phase-9"),
              ("PCC split mix", 120, 100, 140, "s", "M", "[PFD] Phase-9"),
              ("Batch temperature", "55-58", 50, 62, "C", "L", "[PFD] Phase-9")],
         interlocks=["IF vacuum weaker than -520 mmHg during powder draw THEN rotary valve shuts [PFD]; extend hold +1 min/split [CRIT]",
                     "IF split-to-split PCC variance > +/-10 % of 546 kg THEN flag uneven split metering [CRIT]"],
         ph_risk="Low [CRIT]", sg_risk="Medium - 21 % of batch mass; de-aeration efficiency [CRIT]"),
    dict(n=10, name="TiO2 Whitener Induction", stage="III", unit="T-153", dur_target=3, dur_band=(2, 6),
         materials=["tio2"], operation="TiO2 TO LIYUAN",
         expected="52 kg TiO2 educted at -550/-525 mmHg, 2 x 5 s air purge, 60 s dispersion.",
         kpp=[("Induction vacuum", "-550/-525", -555, -525, "mmHg", "L-M", "[PFD] Phase-10"),
              ("Dispersion hold", 60, 50, 90, "s", "L-M", "[PFD] Phase-10"),
              ("Batch temperature", "52-55", 48, 60, "C", "L", "[PFD] Phase-10")],
         interlocks=["IF TiO2 hold > 15 min THEN flag scheduling/queue delay (not a process-safety event) [CRIT]"],
         ph_risk="Negligible [CRIT]", sg_risk="Low (~1 % of batch) [CRIT]"),
    dict(n=11, name="SLS Surfactant Dosing (<=52C interlock)", stage="IV", unit="T-153", dur_target=5, dur_band=(3, 10),
         materials=["sls"], operation="SLS DOSING",
         expected="WAC gate <= 52.0C, vacuum -530/-520 mmHg, 390.78 kg liquid SLS, 180 s controlled emulsification.",
         kpp=[("Cooling gate WAC", 52.0, 41.6, 52.0, "C", "Critical(G3)", "[PFD] Phase-11 (observed 41.5-49.9 [GB])"),
              ("SLS mass", 390.78, 390.1, 391.4, "kg", "Critical", "[PFD] Phase-11"),
              ("Induction vacuum", "-530/-520", -535, -515, "mmHg", "Critical", "[PFD] Phase-11"),
              ("Emulsification mix", 180, 150, 210, "s", "H", "[PFD] Phase-11")],
         interlocks=["G3: IF TT-153 > 52.0C THEN SLS dosing valve locked closed [PFD][CRIT]",
                     "IF vacuum weaker than -515 mmHg during/after SLS THEN flag critical SG risk; extend Phase-14 hold +2 min [CRIT]"],
         ph_risk="Low [CRIT]", sg_risk="HIGHEST single risk point with Phase 14 - foam stabilisation of entrained air [CRIT]"),
    dict(n=12, name="RNCC Heavy Chalk Induction", stage="IV", unit="T-153", dur_target=8, dur_band=(5, 12),
         materials=["rncc"], operation="CHALK TO LIYUAN (RNCC)",
         expected="1,222 kg RNCC at -530/-520 mmHg, 240 s high-load compounding; cooling continues toward 46C.",
         kpp=[("RNCC mass", 1222, 1209.6, 1234.4, "kg", "Critical", "[PFD] Phase-12 (MES transfer target 1,214 kg [PBD])"),
              ("Induction vacuum", "-530/-520", -535, -515, "mmHg", "H", "[PFD] Phase-12"),
              ("Compounding mix", 240, 210, 300, "s", "H", "[PFD] Phase-12"),
              ("Batch temperature", "44-48", 40, 52, "C", "M", "[PFD] Phase-12")],
         interlocks=["IF RNCC charge > 1,234.4 kg THEN high mass-balance alarm; hold before flavor [PFD][CRIT]"],
         ph_risk="Low [CRIT]", sg_risk="Medium-High by mass [CRIT]"),
    dict(n=13, name="Flavor & Preservative Dosing (<=46C interlock)", stage="IV", unit="T-153", dur_target=6, dur_band=(4, 10),
         materials=["flavor", "benzyl", "flavor_premix"], operation="FLAVOR DOSING",
         expected="72.8 kg premix (57.2 flavor + 15.6 benzyl alcohol) educted at -520/-510 mmHg after WAC <= 46.0C; 180 s dispersion.",
         kpp=[("Cooling gate WAC", 46.0, 36.4, 46.0, "C", "Critical(G3)", "[PFD] Phase-13 (observed up to 47.99 [GB])"),
              ("Premix mass", 72.8, 71.5, 74.0, "kg", "H", "[PFD] Phase-13"),
              ("Induction vacuum", "-520/-510", -525, -505, "mmHg", "Critical", "[PFD] Phase-13"),
              ("Dispersion timer", 180, 150, 210, "s", "H", "[PFD] Phase-13")],
         interlocks=["G3: IF TT-153 > 46.0C THEN flavor valve locked closed [PFD][CRIT]",
                     "IF vacuum deeper than -530 mmHg THEN warn volatile stripping [PFD]; deeper than -510 flag flash-off risk [CRIT]"],
         ph_risk="Negligible [CRIT]", sg_risk="Low-Medium [CRIT]"),
    dict(n=14, name="Final Deep-Vacuum De-Aeration, Homogenization & QA Release", stage="V", unit="T-153", dur_target=23,
         dur_band=(18, 30), materials=[], transfers=["batch_drop"], operation="FINAL MIXING / BATCH KRS CHECK / TRANSFER CREAM",
         expected="Vacuum ramp -700 -> -750 mmHg, gate -695 mmHg, 600 s hold under full drives, drives stop, pH & SG checks, drop to T-141.",
         kpp=[("Deep vacuum ramp", -750, -760, -700, "mmHg", "Critical", "[PFD] Phase-14"),
              ("De-aeration gate WAV", -695, -696, -695, "mmHg", "Critical", "[PFD] Phase-14"),
              ("Critical hold timer", 600, 600, 720, "s", "Critical", "[PFD] Phase-14"),
              ("In-process pH", 9.65, 9.0, 10.3, "pH", "CQA", "[PFD] Phase-14"),
              ("In-process SG", 1.62, 1.55, 1.65, "g/cc", "CQA", "[PFD] Phase-14"),
              ("Drop tank discharge", 5200, 5180, 5220, "kg", "H", "[PFD] Phase-14")],
         interlocks=["Hold timer does not start until vacuum crosses -695 mmHg; pauses if vacuum lost [PFD][CRIT]",
                     "Composite: IF Phase-8 overshoot / Phase-11 weak vacuum / Phase-13 deep vacuum flags THEN extend hold to 12 min [CRIT]",
                     "IF pH or SG out of release limits THEN CNF blocked, no discharge [PFD]"],
         ph_risk="Confirmation point only - no chemical lever left [CRIT]", sg_risk="THE SG control point [CRIT]"),
]
PHASE_BY_N = {p["n"]: p for p in PHASES}
TOTAL_TARGET_MIN = sum(p["dur_target"] for p in PHASES)   # 295 min [PFD] 'All Phase'

# Cross-phase global interlocks [CRIT] 'Interlocks'
GLOBAL_INTERLOCKS = {
    "G1": "IF batch temperature entering Phase 5 < 52.0C THEN block disperser start (hydration efficiency collapses).",
    "G2": "IF Phase-8 vacuum fails to reach -550 mmHg THEN do not proceed to any induction phase 9-13.",
    "G3": "IF batch temperature > 52.0C THEN block SLS (Phase 11); IF > 46.0C THEN block flavor (Phase 13).",
    "G4": "IF any single-phase mass deviation exceeds its capability band THEN carry a Mass Balance Flag to the Phase-14 release decision.",
    "G5": "IF total batch cycle time > ~3.5 h THEN flag extended cycle; review Phase 6 and 7 durations first.",
}

# Historical cycle-time statistics quoted in [PDF] 4.2 (595-batch audit; the dataset itself is NOT attached)
PDF_BOTTLENECK_AUDIT = {   # ISA-88 phase -> (target_min, actual_mean_min, variance_min) ; PDF phase numbers converted
    4: (18, 24.2, 6.2),    # PDF "Ph 5 Gel Kettle heating lag" (= our Phase 4 heat ramp component)
    9: (24, 31.5, 7.5),    # PDF "Ph 11 chalk pneumatic transfer" (= our Phase 9 PCC)
    11: (14, 21.8, 7.8),   # PDF "Ph 12 cooling lag to 52C" (= our Phase 11 SLS gate)
    13: (22, 28.4, 6.4),   # PDF "Ph 13 cooling lag to 46C" (= our Phase 13 flavor gate)
    14: (15, 18.2, 3.2),   # PDF "Ph 14 deep vacuum drawdown lag"
}

# PDF phase number -> ISA-88 phase number(s) used in this project
PDF_TO_ISA88 = {1: [1], 2: [2], 3: [3], 4: [4], 5: [4], 6: [5], 7: [6], 8: [7], 9: [8], 10: [9], 11: [9],
                12: [10, 11], 13: [12, 13], 14: [14]}

# Which phases carry documented leverage on each CQA ([CRIT] 'Features', [PFD] 'All Phase' notes)
CQA_DRIVERS = {
    "ph": {"documented": [1, 2, 6, 7], "primary": 7,
           "note": "Set by cumulative alkaline mass balance: NaHCO3 (P1), L-arginine (P2), Na-silicate (P7); cook completeness (P6) drives drift."},
    "sg": {"documented": [5, 8, 9, 11, 12, 13, 14], "primary": 14,
           "note": "rho_ideal from masses (P9/P12 chalk) minus entrained air set by P8 baseline vacuum, P11 SLS temperature/vacuum, P14 hold."},
}

# Observed reference values quoted in the sources (used for sanity checks and docs)
REFERENCE_BATCHES = {
    "04267": {"source": "[PBD] Batch_04267_Timings", "train": "INOCM3 (Train 3)", "lot": "6219IN083C",
              "ph": 9.78, "sg": 1.62, "drop_kg": 5173.0, "date": "2026-08-07/08"},
    "04380": {"source": "[GB] Colgate Report + [CRIT] Anomaly Score (12-Aug-26)", "ph": 9.65, "sg": 1.62, "drop_kg": 5184.0,
              "date": "2026-08-12"},
}

# ----------------------------------------------------------------------------------------------
# Authoritative Master Recipe Steps & Target Process Timings (from CDC Phase Breakdown & Timings)
# ----------------------------------------------------------------------------------------------
MASTER_RECIPE_STEPS = [
    # Phase 1: Sorbitol Slurry (T-131)
    {"phase": 1, "unit": "T-131", "unit_name": "Sorbitol Weigh Tank T-131", "procedure": "SORBITOL", "operation": "SORBITOL SLURRY", "code": "STR", "desc": "Tare and initialize Sorbitol Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 1, "unit": "T-131", "unit_name": "Sorbitol Weigh Tank T-131", "procedure": "SORBITOL", "operation": "ADD Sorbitol", "code": "ADD", "desc": "Automatic dosing of Bulk Sorbitol 70%", "category": "Automatic Dosing", "target_time_min": 8.0, "target_time_sec": 480, "target_qty": 1099.85, "uom": "Kg", "is_side_prep": False},
    {"phase": 1, "unit": "T-131", "unit_name": "Sorbitol Weigh Tank T-131", "procedure": "SORBITOL", "operation": "ADD Sorbitol", "code": "AGT", "desc": "Start agitator during sorbitol transfer", "category": "Agitation", "target_time_min": 56.0, "target_time_sec": 3360, "target_qty": "80.0 -> 40.0", "uom": "%", "is_side_prep": False},
    {"phase": 1, "unit": "T-131", "unit_name": "Sorbitol Weigh Tank T-131", "procedure": "SORBITOL", "operation": "MAN ADD SORBITOL", "code": "MAN", "desc": "Manual hand addition of Sodium Bicarbonate (2 bags x 13kg)", "category": "Manual Addition", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": 26.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 1, "unit": "T-131", "unit_name": "Sorbitol Weigh Tank T-131", "procedure": "SORBITOL", "operation": "SRB MIXING TIME", "code": "TIM", "desc": "Timed dissolution mixing of Sorbitol & Bicarbonate", "category": "Mixing & Dissolution", "target_time_min": 15.0, "target_time_sec": 900, "target_qty": 900.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 1, "unit": "T-131", "unit_name": "Sorbitol Weigh Tank T-131", "procedure": "SORBITOL", "operation": "SRB MIXING TIME", "code": "SPS", "desc": "Ramp down and stop Sorbitol Tank agitator", "category": "Agitation", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": "40.0 -> 0.0", "uom": "%", "is_side_prep": False},

    # Phase 2: DI Hot Water Active Dissolution (T-135)
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "WATER SLURRY", "code": "STR", "desc": "Tare and initialize DI Water Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "WATER SLURRY", "code": "ADD", "desc": "Automatic dosing of Purified Hot Water (82°C)", "category": "Automatic Dosing", "target_time_min": 2.5, "target_time_sec": 150, "target_qty": 486.46, "uom": "Kg", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "WATER SLURRY", "code": "AGT", "desc": "Start agitator during water slurry compounding", "category": "Agitation", "target_time_min": 50.0, "target_time_sec": 3000, "target_qty": "60.0 -> 20.0", "uom": "%", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "MAN ADD WATER", "code": "MAN", "desc": "Manual hand addition of Potassium Nitrate (2 x 13kg)", "category": "Manual Addition", "target_time_min": 1.5, "target_time_sec": 90, "target_qty": 26.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "MAN ADD WATER", "code": "TIM", "desc": "Dissolution mixing timer for Potassium Nitrate", "category": "Mixing & Dissolution", "target_time_min": 5.0, "target_time_sec": 300, "target_qty": 300.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "MAN ADD WATER", "code": "MAN", "desc": "Manual addition of Sodium Monofluorophosphate (3 bags) & Saccharin", "category": "Manual Addition", "target_time_min": 3.0, "target_time_sec": 180, "target_qty": 53.55, "uom": "Kg", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "MAN ADD WATER", "code": "TIM", "desc": "Dissolution mixing timer for NaMFP and Saccharin", "category": "Mixing & Dissolution", "target_time_min": 5.0, "target_time_sec": 300, "target_qty": 300.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "ADD SORBITOL", "code": "ADD", "desc": "Automatic dosing of second charge of Sorbitol 70%", "category": "Automatic Dosing", "target_time_min": 4.67, "target_time_sec": 280, "target_qty": 460.15, "uom": "Kg", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "MAN ADD WATER", "code": "MAN", "desc": "Manual hand addition of L-Arginine Active (6 bags x 13kg)", "category": "Manual Addition", "target_time_min": 6.0, "target_time_sec": 360, "target_qty": 78.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "MAN ADD WATER", "code": "TIM", "desc": "Final dissolution mixing timer for L-Arginine slurry", "category": "Mixing & Dissolution", "target_time_min": 10.0, "target_time_sec": 600, "target_qty": 600.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 2, "unit": "T-135", "unit_name": "DI Water Weigh Tank T-135", "procedure": "CP HOT WATER", "operation": "MAN ADD WATER", "code": "SPS", "desc": "Ramp down DI Water Tank agitator to stop", "category": "Agitation", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": "20.0 -> 0.0", "uom": "%", "is_side_prep": False},

    # Phase 3: Gum Premix Dosing (BD-110)
    {"phase": 3, "unit": "BD-110", "unit_name": "Bag Dump Hopper BD-110", "procedure": "GUM DOSING", "operation": "GUM DOSING", "code": "STR", "desc": "Tare Bag Dump Hopper scale", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 3, "unit": "BD-110", "unit_name": "Bag Dump Hopper BD-110", "procedure": "GUM DOSING", "operation": "GUM DOSING", "code": "MAN", "desc": "Dump Sodium Carboxymethyl Cellulose (CMC, 2 x 13kg)", "category": "Manual Addition", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": 26.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 3, "unit": "BD-110", "unit_name": "Bag Dump Hopper BD-110", "procedure": "GUM DOSING", "operation": "GUM DOSING", "code": "MAN", "desc": "Dump Xanthan Gum powder (10.4 kg)", "category": "Manual Addition", "target_time_min": 1.0, "target_time_sec": 60, "target_qty": 10.4, "uom": "Kg", "is_side_prep": False},

    # Phase 4: Gel Kettle Charge & Pre-Heat (T-133)
    {"phase": 4, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL PREPARATION", "code": "STR", "desc": "Tare and initialize Gel Preparation Reactor", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 35.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 4, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL PREPARATION", "code": "XFR", "desc": "Transfer Sorbitol Slurry from T-131 to Gel Tank T-133", "category": "Transfer", "target_time_min": 4.0, "target_time_sec": 240, "target_qty": 1125.85, "uom": "Kg", "is_side_prep": False},
    {"phase": 4, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL PREPARATION", "code": "HEA", "desc": "Initiate steam jacket heating for Gel batch", "category": "Heating", "target_time_min": 33.33, "target_time_sec": 2000, "target_qty": "52.0 -> 62.0", "uom": "C", "is_side_prep": False},
    {"phase": 4, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL PREPARATION", "code": "AGT", "desc": "Run Gel Tank low-shear anchor agitator", "category": "Agitation", "target_time_min": 60.0, "target_time_sec": 3600, "target_qty": "30.0 -> 20.0", "uom": "%", "is_side_prep": False},
    {"phase": 4, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GUM WTR XFR", "code": "WAH", "desc": "Wait for temperature interlock before gum transfer", "category": "Heating Hold", "target_time_min": 10.0, "target_time_sec": 600, "target_qty": 52.5, "uom": "C", "is_side_prep": False},

    # Phase 5: Vacuum Gum Induction & Active Slurry Transfer (T-133)
    {"phase": 5, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GUM WTR XFR", "code": "VAC", "desc": "Pull vacuum in Gel Tank for powder eductor induction", "category": "Vacuum Pull", "target_time_min": 20.0, "target_time_sec": 1200, "target_qty": -425.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 5, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GUM WTR XFR", "code": "WAV", "desc": "Wait for vacuum interlock before opening eductor", "category": "Vacuum Hold", "target_time_min": 1.0, "target_time_sec": 60, "target_qty": -400.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 5, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GUM WTR XFR", "code": "AGD", "desc": "Start high-shear disperser for gum hydration", "category": "High Shear Dispersion", "target_time_min": 40.0, "target_time_sec": 2400, "target_qty": "50.0 -> 100.0", "uom": "%", "is_side_prep": False},
    {"phase": 5, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GUM WTR XFR", "code": "XFR", "desc": "Vacuum induct dry CMC/Xanthan Gums via Eductor Hopper", "category": "Powder Induction", "target_time_min": 13.33, "target_time_sec": 800, "target_qty": 36.4, "uom": "Kg", "is_side_prep": False},
    {"phase": 5, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GUM WTR XFR", "code": "XFR", "desc": "Transfer Water/Active Slurry from T-135 into Gel Tank", "category": "Transfer", "target_time_min": 15.0, "target_time_sec": 900, "target_qty": 1104.48, "uom": "Kg", "is_side_prep": False},
    {"phase": 5, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GUM WTR XFR", "code": "SPD", "desc": "Step up disperser speed to 70% then 100%, agitator to 80%", "category": "High Shear Dispersion", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": "70.0 -> 100.0", "uom": "%", "is_side_prep": False},

    # Phase 6: Gel Cooking & Complete Polymer Hydration (T-133)
    {"phase": 6, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL COOKING", "code": "TIM", "desc": "Short de-aeration hold under vacuum before cooking", "category": "Vacuum De-Aeration", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": 120.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 6, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL COOKING", "code": "VSP", "desc": "Vent vacuum to 0 mmHg and set steam heat setpoint to 60°C", "category": "Atmospheric Vent & Heat", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 6, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL COOKING", "code": "WAH", "desc": "Wait for gel temperature to reach 62°C cooking threshold", "category": "Heating Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 62.0, "uom": "C", "is_side_prep": False},
    {"phase": 6, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL COOKING", "code": "TIM", "desc": "GEL COOKING & COMPLETE POLYMER HYDRATION TIMER", "category": "Gel Cooking", "target_time_min": 20.0, "target_time_sec": 1200, "target_qty": 1200.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 6, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "GEL COOKING", "code": "SPD", "desc": "Stop disperser (0%), reduce agitator to hold speed (20%)", "category": "Agitation", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": "0.0% SPD / 20.0% SPS", "uom": "%", "is_side_prep": False},

    # Phase 7: Na-Silicate Incorporation & Water Flush (T-133)
    {"phase": 7, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "N-SILICATE XFR", "operation": "N-Sil to GEL", "code": "XFR", "desc": "Transfer Sodium Silicate (Part 1, 52 kg) into Gel Tank", "category": "Transfer", "target_time_min": 0.75, "target_time_sec": 45, "target_qty": 52.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 7, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "N-SILICATE XFR", "operation": "N-Sil to GEL", "code": "AGD", "desc": "High shear mixing of Sodium Silicate with Gel (Disperser 100%)", "category": "High Shear Dispersion", "target_time_min": 4.67, "target_time_sec": 280, "target_qty": "100.0% AGD / 40.0% SPS", "uom": "%", "is_side_prep": False},
    {"phase": 7, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "WATER FLUSH", "code": "XFR", "desc": "Transfer second silicate rinse / Purified Water Flush (26 kg)", "category": "Transfer", "target_time_min": 0.5, "target_time_sec": 30, "target_qty": 26.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 7, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "WATER FLUSH", "code": "TIM", "desc": "Timed incorporation mix of silicate rinse into gel", "category": "Mixing & Dissolution", "target_time_min": 3.0, "target_time_sec": 180, "target_qty": 180.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 7, "unit": "T-133", "unit_name": "Gel Weigh Tank T-133", "procedure": "GEL TANK", "operation": "WATER FLUSH", "code": "SPD", "desc": "Stop disperser and agitator; Gel Phase Complete (~2345 kg)", "category": "Agitation", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": "0.0% SPD / 0.0% SPS", "uom": "%", "is_side_prep": False},

    # Side Preparations (T-150, T-343, T-347, T-148, T-342, T-134, T-345)
    {"phase": 13, "unit": "T-150", "unit_name": "Benzyl Alcohol Weigh Tank T-150", "procedure": "BENZYL ALCOHOL", "operation": "BENZYL ALCOHOL", "code": "STR", "desc": "Tare Benzyl Alcohol Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 13, "unit": "T-150", "unit_name": "Benzyl Alcohol Weigh Tank T-150", "procedure": "BENZYL ALCOHOL", "operation": "Add Benz Alc", "code": "ADD", "desc": "Automatic dosing of Benzyl Alcohol preservative", "category": "Automatic Dosing", "target_time_min": 8.0, "target_time_sec": 480, "target_qty": 15.6, "uom": "Kg", "is_side_prep": True},
    {"phase": 9, "unit": "T-343", "unit_name": "Abrasive Silica Tank T-343", "procedure": "ABS SILICA", "operation": "ABS SILICA", "code": "STR", "desc": "Tare Silica Powder Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 9, "unit": "T-343", "unit_name": "Abrasive Silica Tank T-343", "procedure": "ABS SILICA", "operation": "ABS SILICA", "code": "ADD", "desc": "Dose Silica-Thickener M01885 powder", "category": "Automatic Dosing", "target_time_min": 6.0, "target_time_sec": 360, "target_qty": 52.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 10, "unit": "T-347", "unit_name": "TiO2 Weigh Hopper T-347", "procedure": "TIO2", "operation": "TIO2", "code": "STR", "desc": "Tare Titanium Dioxide Weigh Hopper", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 10, "unit": "T-347", "unit_name": "TiO2 Weigh Hopper T-347", "procedure": "TIO2", "operation": "TIO2", "code": "MAN", "desc": "Manual addition of TiO2 Whitener (4 bags x 13kg)", "category": "Manual Addition", "target_time_min": 8.0, "target_time_sec": 480, "target_qty": 52.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 11, "unit": "T-148", "unit_name": "Liquid SLS Weigh Tank T-148", "procedure": "SLS", "operation": "SLS", "code": "STR", "desc": "Tare Liquid SLS Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 11, "unit": "T-148", "unit_name": "Liquid SLS Weigh Tank T-148", "procedure": "SLS", "operation": "ADD SLS", "code": "ADD", "desc": "Automatic dosing of Liquid SLS surfactant (foaming agent)", "category": "Automatic Dosing", "target_time_min": 4.0, "target_time_sec": 240, "target_qty": 390.78, "uom": "Kg", "is_side_prep": True},
    {"phase": 9, "unit": "T-342", "unit_name": "Abrasive Powder Tank T-342", "procedure": "ABS PCC/RNCC", "operation": "PCC ADDITION", "code": "STR", "desc": "Tare Heavy Chalk / Abrasive Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 9, "unit": "T-342", "unit_name": "Abrasive Powder Tank T-342", "procedure": "ABS PCC/RNCC", "operation": "PCC ADDITION", "code": "ADD", "desc": "Dose Precipitated Calcium Carbonate (PCC, 2 splits)", "category": "Automatic Dosing", "target_time_min": 15.0, "target_time_sec": 900, "target_qty": 1092.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 12, "unit": "T-342", "unit_name": "Abrasive Powder Tank T-342", "procedure": "ABS PCC/RNCC", "operation": "RNCC ADDITION", "code": "ADD", "desc": "Dose Refined Natural Calcium Carbonate (RNCC, 2 splits)", "category": "Automatic Dosing", "target_time_min": 16.67, "target_time_sec": 1000, "target_qty": 1222.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 7, "unit": "T-134", "unit_name": "NaOH/Na Silicate Tank T-134", "procedure": "N-SILICATE", "operation": "N-SILICATE ADD", "code": "STR", "desc": "Tare Na Silicate Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 7, "unit": "T-134", "unit_name": "NaOH/Na Silicate Tank T-134", "procedure": "N-SILICATE", "operation": "ADD N-SILICATE", "code": "ADD", "desc": "Automatic dosing of N-Silicate solution", "category": "Automatic Dosing", "target_time_min": 7.0, "target_time_sec": 420, "target_qty": 52.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 7, "unit": "T-134", "unit_name": "NaOH/Na Silicate Tank T-134", "procedure": "N-SILICATE", "operation": "WATER FLUSH", "code": "ADD", "desc": "Automatic dosing of Purified Water flush charge", "category": "Automatic Dosing", "target_time_min": 0.5, "target_time_sec": 30, "target_qty": 26.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 13, "unit": "T-345", "unit_name": "Flavor Weigh Tank T-345", "procedure": "FLAVOR", "operation": "FLAVOR", "code": "STR", "desc": "Tare Flavor Weigh Tank", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "Kg", "is_side_prep": True},
    {"phase": 13, "unit": "T-345", "unit_name": "Flavor Weigh Tank T-345", "procedure": "FLAVOR", "operation": "ADD Flavour", "code": "ADD", "desc": "Automatic dosing of CDC Fresh Mint Flavor oil", "category": "Automatic Dosing", "target_time_min": 6.0, "target_time_sec": 360, "target_qty": 57.2, "uom": "Kg", "is_side_prep": True},
    {"phase": 13, "unit": "T-345", "unit_name": "Flavor Weigh Tank T-345", "procedure": "FLAVOR", "operation": "FLAVOR MIXING", "code": "XFR", "desc": "Transfer Benzyl Alcohol from T-350 into Flavor Tank", "category": "Transfer", "target_time_min": 1.5, "target_time_sec": 90, "target_qty": 15.6, "uom": "Kg", "is_side_prep": True},
    {"phase": 13, "unit": "T-345", "unit_name": "Flavor Weigh Tank T-345", "procedure": "FLAVOR", "operation": "FLAVOR MIXING", "code": "AGT", "desc": "Run Flavor Tank agitator at 80% speed", "category": "Agitation", "target_time_min": 3.33, "target_time_sec": 200, "target_qty": 80.0, "uom": "%", "is_side_prep": True},
    {"phase": 13, "unit": "T-345", "unit_name": "Flavor Weigh Tank T-345", "procedure": "FLAVOR", "operation": "FLAVOR MIXING", "code": "TIM", "desc": "Timed homogenization of Mint Flavor & Benzyl Alcohol", "category": "Mixing & Dissolution", "target_time_min": 3.0, "target_time_sec": 180, "target_qty": 180.0, "uom": "Secs", "is_side_prep": True},
    {"phase": 13, "unit": "T-345", "unit_name": "Flavor Weigh Tank T-345", "procedure": "FLAVOR", "operation": "FLAVOR MIXING", "code": "SPS", "desc": "Stop Flavor Tank agitator; Flavor Premix Complete (72.8 kg)", "category": "Agitation", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "%", "is_side_prep": True},

    # Phase 8: Gel Transfer to Mixer & Cooling Init (T-153)
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "LIYUAN MIXER", "code": "STR", "desc": "Initialize and tare Liyuan Main Mixer (3000L)", "category": "Initialization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 137.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "LIYUAN MIXER", "code": "VAC", "desc": "Pull main vacuum inside Liyuan Mixer body", "category": "Vacuum Pull", "target_time_min": 55.0, "target_time_sec": 3300, "target_qty": -575.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "GEL TO LI-YUAN", "operation": "GEL TRANSFER", "code": "WAV", "desc": "Wait for initial vacuum interlock before Gel induction", "category": "Vacuum Hold", "target_time_min": 1.5, "target_time_sec": 90, "target_qty": -550.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "GEL TO LI-YUAN", "operation": "GEL TRANSFER", "code": "XFR", "desc": "Vacuum transfer hot cooked Gel from T-133 into Liyuan Mixer", "category": "Transfer", "target_time_min": 5.0, "target_time_sec": 300, "target_qty": 2344.73, "uom": "Kg", "is_side_prep": False},
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "GEL TO LI-YUAN", "operation": "GEL TRANSFER", "code": "AGT", "desc": "Run Liyuan Main Planetary Agitator at 100% full speed", "category": "Agitation", "target_time_min": 50.0, "target_time_sec": 3000, "target_qty": 100.0, "uom": "%", "is_side_prep": False},
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "GEL TO LI-YUAN", "operation": "GEL TRANSFER", "code": "SCR", "desc": "Run Teflon Wall Scraper blades at 100% speed", "category": "Wall Scraping", "target_time_min": 50.0, "target_time_sec": 3000, "target_qty": 100.0, "uom": "%", "is_side_prep": False},
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "GEL TO LI-YUAN", "operation": "GEL TRANSFER", "code": "HOM", "desc": "Run Bottom High-Shear Rotor-Stator Homogenizer at 100%", "category": "High Shear Homogenization", "target_time_min": 50.0, "target_time_sec": 3000, "target_qty": 100.0, "uom": "%", "is_side_prep": False},
    {"phase": 8, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "GEL TO LI-YUAN", "operation": "GEL TRANSFER", "code": "COL", "desc": "Initiate cooling water circulation through vessel jacket", "category": "Jacket Cooling", "target_time_min": 50.0, "target_time_sec": 3000, "target_qty": 40.0, "uom": "C", "is_side_prep": False},

    # Phase 9: Primary Abrasive Induction (Silica + PCC) (T-153)
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "SILICA TO LIYUAN", "code": "WAV", "desc": "Set vacuum setpoint & wait for Silica induction (-530 mmHg)", "category": "Vacuum Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": -525.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "SILICA TO LIYUAN", "code": "XFR", "desc": "Vacuum induct Silica-Thickener powder from T-343", "category": "Powder Induction", "target_time_min": 3.33, "target_time_sec": 200, "target_qty": 52.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "SILICA TO LIYUAN", "code": "TIM", "desc": "Disperse and incorporate Silica powder into gel matrix", "category": "High Shear Mixing", "target_time_min": 3.0, "target_time_sec": 180, "target_qty": 180.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "WAV", "desc": "Set vacuum & wait for 1st Chalk split (-530 mmHg)", "category": "Vacuum Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": -525.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "XFR", "desc": "Vacuum induct Precipitated Calcium Carbonate (PCC Split 1)", "category": "Powder Induction", "target_time_min": 2.33, "target_time_sec": 140, "target_qty": 550.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "TIM", "desc": "Disperse PCC Split 1 under vacuum", "category": "High Shear Mixing", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": 120.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "WAV", "desc": "Set vacuum & wait for 2nd Chalk split (-530 mmHg)", "category": "Vacuum Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": -525.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "XFR", "desc": "Vacuum induct Precipitated Calcium Carbonate (PCC Split 2)", "category": "Powder Induction", "target_time_min": 2.33, "target_time_sec": 140, "target_qty": 550.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 9, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "TIM", "desc": "Disperse PCC Split 2 under vacuum", "category": "High Shear Mixing", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": 120.0, "uom": "Secs", "is_side_prep": False},

    # Phase 10: TiO2 Whitener Induction (T-153)
    {"phase": 10, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "TiO2 TO LIYUAN", "code": "WAV", "desc": "Set vacuum & wait for TiO2 induction (-550 mmHg)", "category": "Vacuum Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": -525.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 10, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "TiO2 TO LIYUAN", "code": "XFR", "desc": "Vacuum induct Titanium Dioxide Whitener from T-347", "category": "Powder Induction", "target_time_min": 1.33, "target_time_sec": 80, "target_qty": 52.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 10, "unit": "T-347", "unit_name": "TiO2 Weigh Hopper T-347", "procedure": "TIO2", "operation": "TiO2 Flush", "code": "TIM", "desc": "Air blast purge flushes of TiO2 line (2 pulses x 5s)", "category": "Air Purge", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 10.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 10, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "TiO2 TO LIYUAN", "code": "TIM", "desc": "Disperse TiO2 whitener thoroughly across paste", "category": "High Shear Mixing", "target_time_min": 1.0, "target_time_sec": 60, "target_qty": 60.0, "uom": "Secs", "is_side_prep": False},

    # Phase 11: SLS Surfactant Dosing (T-153)
    {"phase": 11, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "SLS DOSING", "code": "WAC", "desc": "COOLING INTERLOCK CHECK: Wait for temp <= 52.0°C before SLS", "category": "Cooling Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 52.0, "uom": "C", "is_side_prep": False},
    {"phase": 11, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "SLS DOSING", "code": "WAV", "desc": "Set vacuum & wait for SLS addition (-530 / -520 mmHg)", "category": "Vacuum Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": -520.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 11, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "SLS DOSING", "code": "XFR", "desc": "Vacuum induct Liquid SLS Surfactant (Foaming Agent) from T-148", "category": "Liquid Dosing", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": 390.78, "uom": "Kg", "is_side_prep": False},
    {"phase": 11, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "SLS DOSING", "code": "TIM", "desc": "Controlled shear incorporation of SLS surfactant", "category": "Mixing & Emulsification", "target_time_min": 3.0, "target_time_sec": 180, "target_qty": 180.0, "uom": "Secs", "is_side_prep": False},

    # Phase 12: RNCC Heavy Chalk Induction (T-153)
    {"phase": 12, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "WAV", "desc": "Set vacuum & wait for Heavy RNCC Chalk (-530 / -520 mmHg)", "category": "Vacuum Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": -520.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 12, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "XFR", "desc": "Vacuum induct Refined Natural Calcium Carbonate (RNCC Chalk)", "category": "Powder Induction", "target_time_min": 3.33, "target_time_sec": 200, "target_qty": 1214.0, "uom": "Kg", "is_side_prep": False},
    {"phase": 12, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "CHALK TO LIYUAN", "code": "TIM", "desc": "High-load compounding mix of Heavy RNCC Chalk", "category": "High Load Compounding", "target_time_min": 4.0, "target_time_sec": 240, "target_qty": 240.0, "uom": "Secs", "is_side_prep": False},

    # Phase 13: Flavor & Preservative Dosing (T-153)
    {"phase": 13, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FLAVOR DOSING", "code": "WAC", "desc": "COOLING INTERLOCK CHECK: Wait for temp <= 46.0°C before Flavor", "category": "Cooling Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 46.0, "uom": "C", "is_side_prep": False},
    {"phase": 13, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FLAVOR DOSING", "code": "WAV", "desc": "Set vacuum & wait for Flavor induction (-520 / -510 mmHg)", "category": "Vacuum Hold", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": -510.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 13, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FLAVOR DOSING", "code": "XFR", "desc": "Vacuum transfer CDC Fresh Mint Flavor Premix from T-345", "category": "Liquid Dosing", "target_time_min": 2.5, "target_time_sec": 150, "target_qty": 72.8, "uom": "Kg", "is_side_prep": False},
    {"phase": 13, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FLAVOR DOSING", "code": "TIM", "desc": "Disperse volatile mint flavor oils throughout paste", "category": "Mixing & Emulsification", "target_time_min": 3.0, "target_time_sec": 180, "target_qty": 180.0, "uom": "Secs", "is_side_prep": False},

    # Phase 14: Final Deep-Vacuum De-Aeration & QA Release (T-153)
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FINAL MIXING", "code": "VSP", "desc": "Ramp vacuum to maximum deep de-aeration setpoint (-750 mmHg)", "category": "Deep Vacuum Pull", "target_time_min": 2.0, "target_time_sec": 120, "target_qty": -750.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FINAL MIXING", "code": "WAV", "desc": "Wait for vacuum to cross -695.0 mmHg threshold", "category": "Deep Vacuum Verification", "target_time_min": 0.25, "target_time_sec": 15, "target_qty": -695.0, "uom": "mmHg", "is_side_prep": False},
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FINAL MIXING", "code": "TIM", "desc": "CRITICAL FINAL DE-AERATION & HOMOGENIZATION UNDER VACUUM", "category": "Deep Vacuum De-Aeration", "target_time_min": 10.0, "target_time_sec": 600, "target_qty": 600.0, "uom": "Secs", "is_side_prep": False},
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "FINAL MIXING", "code": "SPS", "desc": "Stop all drives (Agitator 0%, Scraper 0%, Homogenizer 0%, Vent 0)", "category": "Process Completion", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": 0.0, "uom": "%", "is_side_prep": False},
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "BATCH KRS CHECK", "code": "LOT", "desc": "Generate and register Batch Lot Record in MES", "category": "Data Logging", "target_time_min": 0.08, "target_time_sec": 5, "target_qty": "Lot ID Created", "uom": "-", "is_side_prep": False},
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "BATCH KRS CHECK", "code": "PHC", "desc": "Perform in-process pH laboratory quality check", "category": "Quality Verification", "target_time_min": 4.0, "target_time_sec": 240, "target_qty": 9.65, "uom": "pH", "is_side_prep": False},
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "BATCH KRS CHECK", "code": "SPG", "desc": "Perform in-process Specific Gravity / Density quality check", "category": "Quality Verification", "target_time_min": 0.25, "target_time_sec": 15, "target_qty": 1.62, "uom": "gm/cc", "is_side_prep": False},
    {"phase": 14, "unit": "T-153", "unit_name": "Liyuan Main Vacuum Mixer T-153", "procedure": "LIYUAN MIXER", "operation": "TRANSFER CREAM", "code": "CNF", "desc": "QA Operator authorization and batch release confirmation", "category": "Authorization", "target_time_min": 0.17, "target_time_sec": 10, "target_qty": "Batch Release Approved", "uom": "-", "is_side_prep": False},
    {"phase": 14, "unit": "T-141", "unit_name": "Drop Tank T-141", "procedure": "LIYUAN MIXER", "operation": "TRANSFER CREAM", "code": "XFR", "desc": "Pump discharge finished toothpaste to Drop Tank T-141", "category": "Discharge Transfer", "target_time_min": 6.0, "target_time_sec": 360, "target_qty": 5200.0, "uom": "Kg", "is_side_prep": False},
]


def match_master_step(procedure: str | None, operation: str | None, code: str | None, equipment: str | None) -> dict | None:
    """Find the best matching recipe step in MASTER_RECIPE_STEPS."""
    p_str = (procedure or "").lower().strip()
    op_str = (operation or "").lower().strip()
    c_str = (code or "").upper().strip()
    eq_str = equipment or ""

    # Exact code and procedure/operation match
    for step in MASTER_RECIPE_STEPS:
        if eq_str and step["unit"] != eq_str:
            continue
        if c_str and step["code"] != c_str:
            continue
        s_proc = step["procedure"].lower()
        s_op = step["operation"].lower()
        if (s_proc in p_str or p_str in s_proc) and (s_op in op_str or op_str in s_op):
            return step

    # Match by equipment and code
    for step in MASTER_RECIPE_STEPS:
        if eq_str and step["unit"] == eq_str and c_str and step["code"] == c_str:
            return step

    # Match by code and procedure keyword
    for step in MASTER_RECIPE_STEPS:
        if c_str and step["code"] == c_str:
            s_proc = step["procedure"].lower()
            if s_proc in p_str or p_str in s_proc:
                return step

    return None


def phase_short_name(n: int) -> str:
    names = {1: "Sorbitol slurry", 2: "Hot-water actives", 3: "Gum dosing", 4: "Gel charge & pre-heat",
             5: "Gum induction", 6: "Gel cooking", 7: "Na-silicate (pH lock)", 8: "Gel transfer & vacuum",
             9: "Silica + PCC", 10: "TiO2", 11: "SLS (<=52C)", 12: "RNCC chalk", 13: "Flavor (<=46C)", 14: "Deep vacuum & QA"}
    return names[n]


def export_json() -> dict:
    """Serialisable copy of the knowledge base for the dashboard."""
    return {
        "cqa": CQA, "phases": PHASES, "materials": MATERIALS, "transfers": TRANSFERS, "equipment": EQUIPMENT,
        "global_interlocks": GLOBAL_INTERLOCKS, "cqa_drivers": CQA_DRIVERS, "total_target_min": TOTAL_TARGET_MIN,
        "pdf_to_isa88": PDF_TO_ISA88, "reference_batches": REFERENCE_BATCHES,
        "master_recipe_steps": MASTER_RECIPE_STEPS,
        "short_names": {n: phase_short_name(n) for n in range(1, 15)},
    }


"""
Plain-language explanations for people who do not know the process, plus the parameters that drive the
illustrated phase diagrams in the dashboard.  Facts come from knowledge.py (the source documents); the wording
here is only a simplification of them.
"""
from __future__ import annotations
from .knowledge import PHASES, phase_short_name

# illustration parameters per phase: which vessel, jacket, vacuum depth (0..1), drives, what flows in, bubbles
ILLUSTRATION = {
    1: dict(vessel="tank", label="T-131", jacket=None, vacuum=0.0, agitator="slow", inflow="liquid", powder=True, temp="25 °C", note="sorbitol + bicarbonate"),
    2: dict(vessel="tank", label="T-135", jacket="hot", vacuum=0.0, agitator="medium", inflow="liquid", powder=True, temp="82 °C", note="hot water + four salts"),
    3: dict(vessel="hopper", label="BD-110", jacket=None, vacuum=0.0, agitator=None, inflow=None, powder=True, temp="ambient", note="dry gums staged"),
    4: dict(vessel="kettle", label="T-133", jacket="steam", vacuum=0.0, agitator="slow", inflow="liquid", powder=False, temp="25 → 52.5 °C", note="slurry charged, steam ramp"),
    5: dict(vessel="kettle", label="T-133", jacket="steam", vacuum=0.55, agitator="fast", inflow="liquid", powder=True, temp="52 → 58 °C", note="gums educted under vacuum"),
    6: dict(vessel="kettle", label="T-133", jacket="steam", vacuum=0.0, agitator="slow", inflow=None, powder=False, temp="62 °C hold", note="20-minute cook"),
    7: dict(vessel="kettle", label="T-133", jacket="steam", vacuum=0.0, agitator="fast", inflow="liquid", powder=False, temp="60–62 °C", note="silicate + flush — pH lock"),
    8: dict(vessel="mixer", label="T-153", jacket="chill", vacuum=0.75, agitator="fast", inflow="gel", powder=False, temp="62 → 40 °C", note="gel pulled in by vacuum"),
    9: dict(vessel="mixer", label="T-153", jacket="chill", vacuum=0.7, agitator="fast", inflow=None, powder=True, temp="55 °C", note="silica + chalk ×2"),
    10: dict(vessel="mixer", label="T-153", jacket="chill", vacuum=0.72, agitator="fast", inflow=None, powder=True, temp="52 °C", note="whitener"),
    11: dict(vessel="mixer", label="T-153", jacket="chill", vacuum=0.69, agitator="medium", inflow="liquid", powder=False, temp="≤ 52 °C gate", note="surfactant"),
    12: dict(vessel="mixer", label="T-153", jacket="chill", vacuum=0.69, agitator="fast", inflow=None, powder=True, temp="44–48 °C", note="heavy chalk"),
    13: dict(vessel="mixer", label="T-153", jacket="chill", vacuum=0.68, agitator="medium", inflow="liquid", powder=False, temp="≤ 46 °C gate", note="flavor premix"),
    14: dict(vessel="mixer", label="T-153", jacket="chill", vacuum=1.0, agitator="fast", inflow=None, powder=False, temp="38–40 °C", note="deep vacuum, bubbles out", bubbles=True),
}

# simple English, three sentences each: what happens / why it matters / what can go wrong
PLAIN = {
    1: ("Liquid sorbitol (a sweet, syrupy humectant) is metered into a weigh tank and two bags of sodium bicarbonate are stirred in for 15 minutes.",
        "Bicarbonate is the first alkaline buffer, so it starts setting the final pH of the paste.",
        "If the crystals are not fully dissolved, pockets of undissolved bicarbonate can shift pH and release gas later."),
    2: ("Hot purified water at 82 °C dissolves potassium nitrate, the fluoride active (SMFP), saccharin and L-arginine; a second sorbitol charge is added.",
        "This solution carries the active ingredients and the arginine buffer, which both set potency and pH.",
        "Water that is too cold slows dissolution; undissolved actives keep dissolving after packing and drift the pH."),
    3: ("Two bags of CMC and one bag of xanthan gum are tipped into a hopper, ready to be sucked into the kettle.",
        "These gums are the thickeners that give toothpaste its body.",
        "If the dry gums sit too long they pick up moisture and form lumps (fish-eyes) that never dissolve."),
    4: ("The sorbitol slurry is transferred into the gel kettle and steam in the jacket warms it to 52.5 °C.",
        "Gums only hydrate properly above 52 °C, so this temperature is a hard gate before the next phase.",
        "Low steam pressure makes this the most time-variable step; a cold batch would hydrate badly."),
    5: ("Vacuum is pulled on the kettle (about −425 mmHg) and the gums are educted below the surface while the hot active solution is transferred; the high-shear disperser runs up to 100 %.",
        "Vacuum stops the powder floating and whips in less air; shear breaks the gum into a smooth sol.",
        "Weak vacuum with high shear entrains micro-bubbles that stay in the paste and lower the final density."),
    6: ("The kettle is vented and held at 60–62 °C for 20 minutes with the disperser off.",
        "Heat gives the polymer chains the energy to unfold and build the gel network.",
        "A cook below 60 °C or shorter than 18 minutes leaves the gel under-hydrated and the pH can drift afterwards."),
    7: ("52 kg of sodium silicate is pumped in under full shear, then 26 kg of water flushes the line.",
        "Silicate is the main alkali: every kilogram moves the final pH by about 0.08, and the pH is essentially locked here.",
        "An under-dose or an incomplete flush is the most direct cause of a low-pH batch."),
    8: ("The mixer is evacuated to −575 mmHg and the hot gel is pulled across through a vacuum line; agitator, scraper and homogenizer start and jacket cooling begins.",
        "A deep, stable baseline vacuum is what lets air be removed from everything added afterwards.",
        "If the vacuum does not reach −550 mmHg, every later powder addition traps more air."),
    9: ("Silica thickener and then precipitated chalk (in two halves of 546 kg) are drawn in under vacuum with short dispersion holds between them.",
        "These powders are about a quarter of the batch mass and set most of the paste's density.",
        "Adding the chalk in one go would jam the mixer; weak vacuum lets powder dust and air in."),
    10: ("Four bags of titanium dioxide are drawn in, the line is purged with air pulses and the paste is dispersed for one minute.",
         "TiO₂ makes the paste opaque and white.",
         "This step often waits in a queue; the delay is a scheduling issue, not a quality risk."),
    11: ("Once the paste has cooled below 52 °C, 390.78 kg of liquid SLS (the foaming detergent) is drawn in and gently emulsified for 3 minutes.",
         "SLS is a surfactant: added hot or under weak vacuum it stabilises any trapped air as foam, which lowers the final density.",
         "The 52 °C interlock and the −515 mmHg vacuum limit are the two most important density protections."),
    12: ("1,222 kg of natural chalk — the single largest addition — is drawn in and compounded for 4 minutes at high load.",
         "This is what turns the suspension into a stiff paste and brings the density to its final level.",
         "Over-charging raises density beyond the limit; under-mixing leaves dense pockets."),
    13: ("After cooling below 46 °C, the mint flavour / benzyl-alcohol premix is drawn in under a shallow vacuum and dispersed for 3 minutes.",
         "Flavour oils are volatile: above 46 °C or under deep vacuum they boil off into the vacuum system.",
         "A hot flavour addition cannot be corrected afterwards — the taste is lost."),
    14: ("The vacuum is ramped to −750 mmHg; once −695 mmHg is crossed the paste is held for 10 minutes with all drives running, then stopped, checked for pH and density, and dropped to the storage tank.",
         "Expanding bubbles rise and burst under deep vacuum — this hold is what finally sets the specific gravity.",
         "Cutting the hold short or losing vacuum leaves the paste under-dense and the batch is rejected."),
}

MODEL_STEPS = [
    ("Upload", "A ZIP with the MES step records of one or more batches (the same layout as the real batch 04267).", "upload"),
    ("Validate", "Files are checked for safety, columns are mapped to the standard names, timestamps, duplicates and missing values are flagged.", "check"),
    ("Map to phases", "Every record is assigned to one of the 14 phases from its unit (tank) and its position in the recipe sequence.", "map"),
    ("Build features", "For each phase only the data available up to that phase is turned into numbers: masses charged, gate temperatures, vacuum levels, hold times, operative durations.", "features"),
    ("Physics", "Documented relations give a prior: air-free density from the masses, pH shift of 0.082 per kg of silicate.", "physics"),
    ("Predict", "Per-phase models (validated batch-by-batch) estimate the final pH and density with a 90 % band; a plant-calibration layer corrects the bias learned from real batches with known results.", "predict"),
    ("Compare", "Each variable is compared with the Golden envelope of good batches and with the documented limits.", "compare"),
    ("Explain", "Quality, time and process anomalies are listed with reason, severity and the document that defines the limit.", "explain"),
]


def phase_explanations() -> list:
    out = []
    for p in PHASES:
        n = p["n"]
        what, why, risk = PLAIN[n]
        out.append({"n": n, "name": p["name"], "short": phase_short_name(n), "stage": p["stage"], "unit": p["unit"],
                    "what": what, "why": why, "risk": risk, "illustration": ILLUSTRATION[n],
                    "dur_target": p["dur_target"], "dur_band": p["dur_band"], "materials": p["materials"],
                    "transfers": p.get("transfers", []), "interlocks": p["interlocks"], "ph_risk": p["ph_risk"], "sg_risk": p["sg_risk"],
                    "expected": p["expected"], "kpp": [list(k) for k in p["kpp"]]})
    return out

"""
Physics-informed estimators built ONLY from relationships that are quantified in the source documents.

  * Air-free density   rho_ideal = M_total / sum(m_i / rho_i)                       [PDF] 3.2
  * Measured SG        SG = rho_ideal * (1 - eps_air)   (rho_air negligible)         [PDF] 3.2
  * pH lever           dpH = +0.082 per kg sodium silicate vs. 52.0 kg target        [PFD] Phase-7, 'All Phase' note 2
  * pH lock            +/-0.07 pH once silicate is in (Phase 7)                      [PDF] 4.3

Everything else that influences pH/SG in the documents is qualitative (direction and mechanism only), so it
is handled as a warning/constraint (anomaly.py) or learned empirically (model.py) - never as an invented equation.
"""
from __future__ import annotations
import numpy as np
from .knowledge import DENSITY, DENSITY_OTHER_CALIBRATED, MATERIALS, MATERIAL_BY_KEY, CQA, \
    PH_SENSITIVITY_SILICATE_PER_KG, PH_LOCK_UNCERTAINTY

# which material keys count toward the air-free density (the 'flavor_premix' is the sum of flavor+benzyl -> skip)
_DENSITY_MATERIALS = [m for m in MATERIALS if not m.get("derived")]


def rho_ideal_from_masses(masses: dict, use_targets_for_missing: bool = True) -> tuple[float, dict]:
    """
    Air-free density (g/cc) from the component masses actually charged.
    masses: {material_key: kg}; missing keys use the recipe target when use_targets_for_missing (flagged 'projected').
    """
    total_m, total_v, detail, projected = 0.0, 0.0, {}, []
    for m in _DENSITY_MATERIALS:
        key = m["key"]
        kg = masses.get(key)
        if kg is None or (isinstance(kg, float) and np.isnan(kg)):
            if not use_targets_for_missing:
                continue
            kg = m["target"]; projected.append(key)
        rho = DENSITY_OTHER_CALIBRATED if m["density"] == "other" else DENSITY[m["density"]]
        total_m += kg
        total_v += kg / rho
        detail[key] = dict(kg=round(float(kg), 3), rho=rho)
    rho = (total_m / total_v) / 1000.0 if total_v else np.nan
    return rho, dict(total_mass_kg=round(total_m, 2), total_volume_m3=round(total_v, 5), projected=projected, components=detail)


def nominal_rho_ideal() -> float:
    return rho_ideal_from_masses({}, True)[0]


def sg_from_air(rho_ideal: float, eps_air: float) -> float:
    return rho_ideal * (1.0 - eps_air) + DENSITY["air"] / 1000.0 * eps_air


def entrained_air_from_sg(sg: float, rho_ideal: float) -> float:
    """Volume fraction of entrained air implied by a measured SG (inverse of sg_from_air)."""
    return (rho_ideal - sg) / (rho_ideal - DENSITY["air"] / 1000.0)


def ph_prior(silicate_kg=None, flush_kg=None) -> dict:
    """
    Documented pH prior.  Before the silicate is dosed only the nominal is known.
    An incomplete flush leaves silicate in the line ([PFD] Phase-7 'Incomplete flushes cause low-pH batches') - the
    documents give no kg-equivalent, so it is reported as a flag, not a numeric shift.
    """
    nominal = CQA["ph"]["nominal"]
    if silicate_kg is None or (isinstance(silicate_kg, float) and np.isnan(silicate_kg)):
        return dict(ph=nominal, basis="nominal (silicate not yet dosed)", locked=False, half_width=None)
    dev = float(silicate_kg) - MATERIAL_BY_KEY["na_silicate"]["target"]
    ph = nominal + PH_SENSITIVITY_SILICATE_PER_KG * dev
    flags = []
    if flush_kg is not None and not np.isnan(flush_kg) and flush_kg < MATERIAL_BY_KEY["water_flush"]["band"][0]:
        flags.append("flush below 24.4 kg - silicate may be left in line (low-pH risk, un-quantified)")
    return dict(ph=round(ph, 3), basis=f"9.65 + 0.082 x ({silicate_kg:.2f} - 52.0) kg silicate", locked=True,
                half_width=PH_LOCK_UNCERTAINTY, silicate_dev_kg=round(dev, 3), flags=flags)


def spec_status(value, cqa: str) -> dict:
    """Compare a value with the documented release / QA limits."""
    c = CQA[cqa]
    lo, hi = c["release_spec"]
    out = dict(value=value, release_spec=[lo, hi], in_release_spec=None)
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return out
    out["in_release_spec"] = bool(lo <= value <= hi)
    if cqa == "sg":
        qlo, qhi = c["qa_spec"]
        out["qa_spec"] = [qlo, qhi]
        out["in_qa_spec"] = bool(qlo <= value <= qhi)
        out["in_spec"] = out["in_release_spec"] and out["in_qa_spec"]
    else:
        out["in_spec"] = out["in_release_spec"]
    out["nominal"] = c["nominal"]
    out["offset_from_nominal"] = round(float(value - c["nominal"]), 4)
    return out

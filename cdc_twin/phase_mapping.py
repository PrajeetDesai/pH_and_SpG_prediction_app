"""
Map canonical MES step records to the 14 ISA-88 phases, determine batch status and progress.

Mapping logic (see docs/PHASE_MAP.md):
  * feed/weigh units map directly to the phase that consumes the material (side preparation, flagged
    is_side_prep=True because in wall-clock time these run in parallel with the main line);
  * Gel Kettle T-133 records are walked in time order through states 4 -> 5 -> 6 -> 7;
  * Liyuan Mixer T-153 records are anchored on material transfers / WAC gates / deep-vacuum setpoints
    (phases 8 .. 14); un-anchored records take the phase of the next anchor (VSP/WAV/WAC - vacuum and
    temperature gates precede an addition) or the previous anchor (TIM holds follow an addition).
"""
from __future__ import annotations
import re
import numpy as np
import pandas as pd

from .knowledge import PHASES, PHASE_BY_N, TOTAL_TARGET_MIN, MATERIALS, TRANSFERS

MAIN_LINE = {"T-131": 1, "T-135": 2, "BD-110": 3, "T-133": None, "T-153": None, "T-141": 14}
SIDE_PREP = {"T-134": 7, "T-343": 9, "T-347": 10, "T-148": 11, "T-150": 13, "T-345": 13, "T-342": None}  # T-342: PCC->9 / RNCC->12

# material / transfer name -> (phase, material key)
_MAT_LOOKUP = []
for m in MATERIALS:
    for alias in m["mes"]:
        _MAT_LOOKUP.append((alias.lower(), m["phase"], m["key"]))
for k, t in TRANSFERS.items():
    for alias in t["mes"]:
        _MAT_LOOKUP.append((alias.lower(), t["phase"], k))
_MAT_LOOKUP.sort(key=lambda x: -len(x[0]))   # longest alias first


def material_key(name: str, target=None, equipment=None):
    """Identify the recipe material/transfer from the MES material name (+ target to split PCC/RNCC, silicate/flush)."""
    if not name:
        return None, None
    low = str(name).lower().strip()
    if "chalk" in low or "calcium carbonate" in low:
        if "rncc" in low or "refined" in low:
            return 12, "rncc"
        if "pcc" in low or "precipitated" in low:
            return 9, "pcc"
        # generic 'Chalk Output': split by target mass (546/550 per PCC split vs 1214/1222 RNCC)
        if target is not None and not np.isnan(target):
            return (12, "rncc") if target >= 900 else (9, "pcc")
        return 9, "pcc"
    if "silicate" in low and equipment in ("T-133", "T-134"):
        # the 26 kg water flush is logged as a second 'Na Silicate Output' / 'CP PURIFIED WATER' on T-134
        if target is not None and not np.isnan(target):
            if 18 <= target <= 35:
                return 7, "water_flush"
            elif target >= 40:
                return 7, "na_silicate"
            else:
                return 7, None
        return 7, "na_silicate"
    if "purified water" in low and equipment == "T-134":
        return 7, "water_flush"
    if "sorbitol" in low and "output" not in low:
        # 1st charge on T-131, 2nd charge on T-135
        if equipment == "T-135" or (target is not None and not np.isnan(target) and target < 800):
            return 2, "sorbitol_2"
        return 1, "sorbitol_1"
    for alias, ph, key in _MAT_LOOKUP:
        if alias in low:
            return ph, key
    return None, None


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def map_phases(df: pd.DataFrame) -> tuple[pd.DataFrame, list]:
    """Add columns phase, material_key, is_side_prep, map_note to a single batch's records."""
    df = df.copy()
    df["phase"] = np.nan
    df["material_key"] = None
    df["is_side_prep"] = False
    df["map_note"] = None
    notes = []
    order = df.sort_values(["start_time", "step"], na_position="last").index

    # 1) material identification everywhere
    for i in order:
        r = df.loc[i]
        if r["is_material"]:
            ph, key = material_key(r["procedure"], _num(r["target"]), r["equipment"])
            df.at[i, "material_key"] = key
            if ph is not None:
                df.at[i, "phase"] = ph

    # 2) direct units
    for i in order:
        eq = df.at[i, "equipment"]
        if eq in MAIN_LINE and MAIN_LINE[eq] is not None:
            if pd.isna(df.at[i, "phase"]):
                df.at[i, "phase"] = MAIN_LINE[eq]
        elif eq in SIDE_PREP:
            df.at[i, "is_side_prep"] = True
            if pd.isna(df.at[i, "phase"]):
                if SIDE_PREP[eq] is not None:
                    df.at[i, "phase"] = SIDE_PREP[eq]
                else:   # T-342 non-material rows (STR): attach to 9
                    df.at[i, "phase"] = 9

    # 3) Gel kettle state machine
    gel = [i for i in order if df.at[i, "equipment"] == "T-133"]
    state = 4
    for i in gel:
        code = df.at[i, "code"]; tgt = _num(df.at[i, "target"]); mk = df.at[i, "material_key"]
        if state == 4 and (code in ("VAC", "WAV", "AGD") or mk in ("gum_induction", "water_slurry")):
            state = 5
        elif state == 5 and (code in ("VSP", "HSP") or (code == "WAH" and not np.isnan(tgt) and tgt >= 59) or
                             (code == "TIM" and df.loc[gel[:gel.index(i)], "material_key"].isin(["water_slurry"]).any())):
            state = 6
        elif state == 6 and (mk in ("na_silicate", "water_flush") or code == "AGD"):
            state = 7
        if mk in ("na_silicate", "water_flush"):
            state = 7
        df.at[i, "phase"] = state if pd.isna(df.at[i, "phase"]) or not df.at[i, "is_material"] else df.at[i, "phase"]
        if not df.at[i, "is_material"]:
            df.at[i, "phase"] = state

    # 4) Liyuan mixer anchors
    liy = [i for i in order if df.at[i, "equipment"] == "T-153"]
    anchors = {}   # index -> phase
    for i in liy:
        code = df.at[i, "code"]; tgt = _num(df.at[i, "target"]); mk = df.at[i, "material_key"]
        if df.at[i, "is_material"] and not pd.isna(df.at[i, "phase"]):
            anchors[i] = int(df.at[i, "phase"])
        elif code == "WAC":
            anchors[i] = 11 if (np.isnan(tgt) or tgt > 49) else 13
        elif code == "VSP" and not np.isnan(tgt) and tgt <= -650:
            anchors[i] = 14
        elif code == "WAV" and not np.isnan(tgt) and tgt <= -650:
            anchors[i] = 14
        elif code in ("PHC", "SPG", "CNF", "LOT"):
            anchors[i] = 14
    pos = {idx: k for k, idx in enumerate(liy)}
    anchor_pos = sorted((pos[i], i) for i in anchors)
    for i in liy:
        if i in anchors:
            df.at[i, "phase"] = anchors[i]; continue
        code = df.at[i, "code"]
        p = pos[i]
        prev = [a for a in anchor_pos if a[0] < p]
        nxt = [a for a in anchor_pos if a[0] > p]
        if code in ("VSP", "WAV", "WAC"):
            if nxt:
                # a TIM between this gate and the next anchor means the gate belongs to the previous addition (e.g. TiO2 purge)
                between = liy[p + 1:nxt[0][0]]
                if any(df.at[j, "code"] == "TIM" for j in between) and prev:
                    df.at[i, "phase"] = anchors[prev[-1][1]]
                else:
                    df.at[i, "phase"] = anchors[nxt[0][1]]
            elif prev:
                df.at[i, "phase"] = anchors[prev[-1][1]]
            else:
                df.at[i, "phase"] = 8
        else:   # TIM, STR, VAC, AGT, SCR, HOM, COL, SPS, SPD, SPA, SPH ...
            if code in ("SPA", "SPS", "SPH", "SPD") and prev and anchors[prev[-1][1]] == 14:
                df.at[i, "phase"] = 14
            elif prev:
                df.at[i, "phase"] = anchors[prev[-1][1]]
            else:
                df.at[i, "phase"] = 8

    # 5) anything still unmapped
    unm = df["phase"].isna()
    if unm.any():
        notes.append(f"{int(unm.sum())} records could not be assigned to a phase (unknown unit/material) and are excluded from features")
        df.loc[unm, "map_note"] = "unmapped"
    df["phase"] = df["phase"].astype("float")

    # 6) sequence sanity on the main line: each phase (4..14) should start no earlier than the previous one
    main = df[(~df["is_side_prep"]) & df["phase"].notna() & df["equipment"].isin(["T-133", "T-153", "T-141"])]
    starts = main.groupby("phase")["start_time"].min()
    bad = []
    for a, b in zip(starts.index[:-1], starts.index[1:]):
        if pd.notna(starts[a]) and pd.notna(starts[b]) and starts[b] < starts[a] - pd.Timedelta(minutes=2):
            bad.append((int(a), int(b)))
    if bad:
        notes.append(f"main-line phase sequence is not chronological at {bad} - check timestamps/records")
    return df, notes


# ----------------------------------------------------------------------------------------------
# Batch status / progress
# ----------------------------------------------------------------------------------------------
def phase_windows(df: pd.DataFrame) -> pd.DataFrame:
    """Start/end/duration of each phase on the main line (side-prep excluded)."""
    rows = []
    main = df[df["phase"].notna() & (~df["is_side_prep"])]
    for n in range(1, 15):
        g = main[main["phase"] == n]
        if g.empty:
            rows.append(dict(phase=n, present=False, start=pd.NaT, end=pd.NaT, duration_min=np.nan, n_records=0))
            continue
        # phase 8's AGT/SCR/HOM/COL run for ~50 min across later phases: cap its end at the first phase-9 start
        start = g["start_time"].min()
        end = g["end_time"].max()
        if n == 8:
            later = main[main["phase"] > 8]
            if not later.empty and pd.notna(later["start_time"].min()):
                end = min(end, later["start_time"].min())
        rows.append(dict(phase=n, present=True, start=start, end=end,
                         duration_min=(end - start).total_seconds() / 60.0 if pd.notna(start) and pd.notna(end) else np.nan,
                         n_records=int(len(g))))
    return pd.DataFrame(rows)


def batch_status(df: pd.DataFrame) -> dict:
    """Current phase, completion flags and duration-weighted progress."""
    win = phase_windows(df)
    present = win[win["present"]]["phase"].tolist()
    main_present = [p for p in present if p >= 4] or present
    last_record = df["end_time"].max() if df["end_time"].notna().any() else df["start_time"].max()
    complete_batch = bool((df["code"] == "CNF").any() or (df["material_key"] == "batch_drop").any())
    if not present:
        return dict(current_phase=None, complete=False, progress_pct=0.0, phases=[], last_record=None)
    current = 14 if complete_batch else int(max(present))
    # phases 1-3 are parallel feed preparation: they count as complete once the main line (>=4) has started
    phases = []
    done_min = 0.0
    for p in PHASES:
        n = p["n"]
        w = win[win["phase"] == n].iloc[0]
        if n < current:
            status = "completed" if w["present"] else "skipped"
        elif n == current:
            status = "completed" if complete_batch else "active"
        else:
            status = "pending"
        if status == "completed":
            done_min += p["dur_target"]
        elif status == "active":
            elapsed = (last_record - w["start"]).total_seconds() / 60.0 if pd.notna(w["start"]) else 0.0
            done_min += p["dur_target"] * float(np.clip(elapsed / p["dur_target"], 0, 1))
        phases.append(dict(phase=n, name=p["name"], status=status, present=bool(w["present"]),
                           start=None if pd.isna(w["start"]) else w["start"].isoformat(),
                           end=None if pd.isna(w["end"]) else w["end"].isoformat(),
                           duration_min=None if pd.isna(w["duration_min"]) else round(float(w["duration_min"]), 2),
                           target_min=p["dur_target"], n_records=int(w["n_records"])))
    progress = 100.0 * done_min / TOTAL_TARGET_MIN
    # a simpler count-based view is also reported
    return dict(current_phase=current, current_phase_name=PHASE_BY_N[current]["name"], complete=complete_batch,
                progress_pct=round(float(progress), 1), progress_basis=f"duration-weighted: sum of target minutes of completed phases (+ elapsed fraction of the active phase) / {TOTAL_TARGET_MIN} min total [PFD 'All Phase']",
                phases_completed=sum(1 for q in phases if q["status"] == "completed"), phases=phases,
                last_record=None if pd.isna(last_record) else last_record.isoformat(),
                missing_phases=[q["phase"] for q in phases if q["status"] == "skipped"])


def records_through_phase(df: pd.DataFrame, k: int) -> pd.DataFrame:
    """Only the records that are legitimately available once phase k is the current phase (no future phases)."""
    return df[df["phase"].notna() & (df["phase"] <= k)]

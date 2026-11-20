# Phase map — the 14 ISA-88 phases, equipment, materials, features and constraints

Numbering follows `CDC_14_Phases_PFD.xlsx` / `CDC_Phases_Criticality.xlsx` / `CDC_PHASE_BREAKDOWN.xlsx`. The PDF's own
numbering maps as: PDF 1–3 → 1–3, PDF 4+5 → 4, PDF 6 → 5, PDF 7 → 6, PDF 8 → 7, PDF 9 → 8, PDF 10+11 → 9, PDF 12 → 10+11,
PDF 13 → 12+13, PDF 14 → 14.

| # | Phase (stage) | Unit | Materials / transfers (target kg) | Key documented constraints | Target min (band) | Main features used | pH / SG leverage |
|---|---|---|---|---|---|---|---|
| 1 | Sorbitol slurry preparation (I) | T-131 | Sorbitol 70 % 1,099.85; SBC 26 (2×13) | TIM ≥ 720 s before transfer; sorbitol 1,094–1,105.7 kg wide band | 25 (20–35) | sorbitol, SBC, dissolution s, duration | pH medium (HCO₃⁻ buffer) / SG low |
| 2 | DI hot-water active dissolution (I) | T-135 | Water 486.46 @82 °C; KNO₃ 26; SMFP 39.51; saccharin 14.04; sorbitol 460.15; L-arginine 78 | water ≥ 78 °C (G1/rule 1 — temperature not in export); dissolution 300+300+600 s | 38 (32–48) | six masses, Σ dissolution s, duration | pH high (buffer, actives) / SG medium (water content) |
| 3 | Gum premix dosing (I) | BD-110 | CMC 26; xanthan 10.4 | hopper dwell ≤ 15 min | 3 (2–6) | CMC, xanthan, total gum, duration, dwell (at P5) | negligible |
| 4 | Gel kettle charge & pre-heat (II) | T-133 | slurry 1,125.85 from T-131 | WAH 52.0 °C G1; steam 1.5–2.0 bar (not in export); > 46 min → heating-rate flag | 38 (28–55; upper only used) | slurry in, gate temperature, HEA peak & run time, gate time | pH low-med / SG low |
| 5 | Vacuum gum induction & slurry transfer (II) | T-133 | gums 36.4 via eductor; slurry 1,104.48 from T-135 | VAC −400…−450 mmHg; disperser ≤ 70 % if vacuum weaker than −400; AGD 34–50 min (> 47 flag) | 40 (34–50) | VAC/WAV actual, gum & slurry mass, AGD run, final disperser %, hopper dwell, duration | pH medium / **SG high** (first air entrainment point) |
| 6 | Gel cooking 60–62 °C (II) | T-133 | — | WAH ≥ 60 °C gates the 1,200 s timer; hold 18–25 min; disperser 0 % | 23 (18–25) | de-aeration s, cook gate °C, hold min, cook value (hold × (T−55)), disperser %, duration | **pH high** (hydration) / SG medium |
| 7 | Na-silicate incorporation & flush (II) | T-133 (+T-134) | silicate 52.0 (50.6–53.4); flush 26 (24.4–27.6) | silicate outside band → critical alarm, QA hold; AGD 100 % for 260–320 s | 9 (6–15) | silicate kg & deviation, flush, AGD run/%, mix s, gel mass estimate | **pH lock: +0.082 pH per kg** / SG low-med |
| 8 | Gel transfer to Liyuan, vacuum pull & cooling (III) | T-153 | gel 2,344.73 (2,335–2,354) | WAV ≤ −550 mmHg G2 (blocks 9–13); VAC −530…−600; flash-boil flag if < −650 while > 58 °C | 58 (45–70) (transfer window used) | VAC & WAV actual, gate time, gel kg, heel, transfer min, COL, drive % | pH low-med / **SG high** (baseline vacuum) |
| 9 | Silica + PCC in 2 splits (III) | T-153 (+T-343, T-342) | silica 52 (49.3–54.7); PCC 1,092 (1,079–1,105) as 546+546 (535–555) | WAV −525…−535; < −520 → valve shuts, +1 min hold; split imbalance > 10 % flag | 16 (12–22) | silica, PCC splits/total/imbalance, mixer vs tank, weakest WAV, Σ holds, duration | pH low / SG medium (21 % of mass) |
| 10 | TiO₂ induction (III) | T-153 (+T-347) | TiO₂ 52 (51.5–52.5) | hold 50–90 s; queue delay > 15 min = scheduling flag | 3 (2–6) | TiO₂ kg, WAV, hold s, queue delay, duration | negligible |
| 11 | SLS dosing ≤ 52 °C (IV) | T-153 (+T-148) | SLS 390.78 (390.1–391.4) | **WAC ≤ 52.0 °C G3**; WAV −515…−535 (weaker → extend P14 +2 min); mix 150–210 s | 5 (3–10) | gate °C & margin, cooling wait, WAV, SLS kg, mix s, duration | pH low / **SG highest** (foam stabilisation) |
| 12 | RNCC heavy chalk (IV) | T-153 (+T-342) | RNCC 1,222 (1,209.6–1,234.4) | > 1,234.4 kg → mass alarm/QA hold; mix 210–300 s | 8 (5–12) | RNCC kg (tank & mixer), WAV, mix s, duration | pH low / SG medium-high |
| 13 | Flavour & preservative ≤ 46 °C (IV) | T-153 (+T-345, T-150) | premix 72.8 = flavour 57.2 + benzyl 15.6 | **WAC ≤ 46.0 °C G3** (warn at 44); WAV −505…−525 (deeper than −530 → flash-off warning); benzyl < 15.1 kg → micro hold | 6 (4–10) | gate °C & margin, cooling wait, WAV, premix/flavour/benzyl kg, mix s, duration | negligible pH / SG low-med |
| 14 | Deep-vacuum de-aeration, QA release (V) | T-153 → T-141 | drop 5,200 (5,180–5,220) | VSP −700…−760; WAV ≤ −695 gates the 600 s hold; hold ≥ 10 min (12 if composite flags); pH/SG release limits | 23 (18–30) | VSP final, WAV actual, hold min, drop kg, duration | pH confirmation / **SG control point** |

Cumulative variables available at every phase: charged mass so far, projected ρ_ideal (actual masses so far + targets
for the rest), documented pH prior, vacuum-flag count (P5/P8/P9/P11/P13 rules), mass-flag count (G4), signed mass
residual, elapsed minutes.

## How MES records are assigned to phases (`cdc_twin/phase_mapping.py`)

* Feed / weigh units map to the phase that consumes the material (T-131→1, T-135→2, BD-110→3, T-134→7, T-343→9,
  T-342→9 (PCC) or 12 (RNCC), T-347→10, T-148→11, T-150/T-345→13, T-141→14). These are *side preparation* records
  (`is_side_prep`), because in wall-clock time they overlap the main line.
* Gel kettle T-133: a state machine 4 → 5 (first VAC/WAV/AGD or gum/slurry transfer) → 6 (first VSP/HSP/WAH ≥ 59 °C or TIM
  after the slurry) → 7 (silicate/flush transfer or AGD).
* Liyuan mixer T-153: records are anchored on material transfers, WAC gates (52 °C → 11, 46 °C → 13), deep-vacuum
  setpoints (≤ −650 mmHg → 14) and PHC/SPG/CNF/LOT (14). Un-anchored VSP/WAV/WAC gates take the next anchor's phase
  (unless a TIM intervenes, e.g. the TiO₂ purge), TIM/drive records take the previous anchor's phase; the initial
  STR/VAC/AGT/SCR/HOM/COL belong to phase 8.
* Chalk transfers without a PCC/RNCC name are split by target mass (< 900 kg → PCC split, else RNCC).

## Batch status and progress

* Current phase = highest main-line phase with records (14 if a CNF or batch-drop record exists).
* Completed / active / pending / skipped per phase; phases 1–3 count as completed once the main line (≥ 4) has started.
* Progress % = Σ target minutes of completed phases (+ elapsed fraction of the active phase) / 295 min (PFD `All Phase`).
  Phases completed /14 is shown alongside.

## Operative phase durations (`features.DURATION_DEF`)

The raw record span of a phase includes long-running agitator / vacuum / cooling steps, so each phase has an explicit
operative definition (e.g. P1 = STR → dissolution TIM end; P4 = STR → 52.5 °C gate cleared; P8 = STR → gel transfer end;
P14 = deep-vacuum VSP → CNF/drop end). Durations are undefined (NaN) while any relevant record is still running, so an
active phase is never flagged "too short".

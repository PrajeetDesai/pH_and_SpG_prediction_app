# Data inventory — what the attachments actually contain

Every attached file was read completely before design. This is what each one holds, how it is used, and what is
missing or inconsistent.

| File | Content found | Used for |
|---|---|---|
| `CDC - Process Recipe.pdf` (19 pp) | Engineering briefing: rheology regimes, equipment kinematics, the 14 phases grouped in 5 stages (own numbering, see below), temperature-gated interlocks (52 °C SLS, 46 °C flavour), CQA specs (pH 9.00–10.30 nominal 9.68; SG 1.580–1.660 nominal 1.620), buffer stoichiometry, ρ_ideal = 1.6185–1.6215 with component densities, SG = ρ_ideal(1−ε_air) and the 0.6 %→−0.010 / 2.5 %→1.579 examples, a cycle-time audit of a **595-batch dataset** (5 phases: target/mean/variance), the digital-twin proposal pH = f(m_silicate, m_SBC, m_arginine, T_cook) with ±0.07 lock uncertainty | `knowledge.py` (CQA, densities, PDF_BOTTLENECK_AUDIT), `physics.py`, anomaly rules |
| `CDC_14_Phases_PFD 1.xlsx` (15 sheets) | Per phase: objective, governing physics, ISA-88 hierarchy, equipment & tags, KPP table (target, operating band, unit, criticality, justification), interlock; `All Phase` sheet with target durations (Σ = 295 min) and two modelling notes (SG governed by P8/P11/P14; pH by NaHCO₃/arginine/silicate, −0.082 pH per kg lost silicate). The `PFD:` rows were empty (Mermaid diagrams not embedded) | `knowledge.py` PHASES / MATERIALS bands, `features.FEATURE_DOC` bands, progress weighting |
| `CDC_PHASE_BREAKDOWN 2.xlsx` (4 sheets) | 102 recipe steps with phase codes and target times/quantities; `Batch_Recipe` summary; `Phase_Code_Legend`; **`Batch_04267_Timings`: the only complete real batch** — 138 MES step records (unit code, step/material, start, end, duration, target, actual, actual 2, UOM) incl. in-process pH 9.78 and SG 1.62 | MES schema (`ingest.py`), phase mapper design, reference batch, sample upload |
| `CDC_Phases_Criticality 2.xlsx` (18 sheets) | Per phase: parameter min/target/max with criticality and whether documented [D] or engineering-derived [E], pH/SG risk, two interlocking rules; cross-phase global interlocks G1–G5; anomaly-score table of batch 04380 (12-Aug-26); feature-engineering recommendations | anomaly rules, duration bands, `CQA_DRIVERS`, feature design |
| `Golden Batch Data- CDC Batch Making (1) 1.xlsx` (5 sheets) | A text note; the phase breakdown again; **`Twinthread Data`: 78 metric rows with Target / Ideal / capability min–max** (aggregated, not per batch); mass balance; **`Colgate Report`: material actual vs target of one batch (04380)** incl. PCC/RNCC split readings | capability bands (`cap` in MATERIALS), second reference batch |
| `CDC_PFD.drawio.html` | draw.io diagram, 2 pages: Sorbitol tank page and Gel/Liyuan page with all weigh tanks (T-131, T-135, BD-110, T-134, T-133, T-342, T-343, T-345, T-150, T-148, T-347, T-153, drop tank) and recipe masses (total 2,344.732 kg gel, 5,200 kg CDC) | schematic layout and equipment list |
| Two PNG equipment diagrams | Internal/external views of T-133 and T-153 with drive speeds, jackets, vacuum transfer and the process-flow legend | schematic design, legend colours |
| **`CDC_Batch_Recipe_SS_1.zip`** | **57 PNG screenshots of the InBatch Recipe Editor** (unit procedures → operations → phases tree of recipe B06000930000-MY). No numeric data. | nothing — not batch data |

## What is missing

1. **Historical batch dataset.** The ZIP that was described as the training/testing data contains recipe screenshots.
   The 595-batch dataset mentioned in the PDF is not attached. Only two batches with final pH/SG exist (04267 full
   timeline; 04380 materials only). → The project ships a synthetic demonstration history in the exact MES layout and
   documents it as such (`docs/MODEL_CARD.md`). Retraining on the real export is one command.
2. **Continuous sensor trends.** The MES step export has no time series (no water temperature TT-135, steam pressure,
   agitator current, jacket temperatures). Features are step-level.
3. **Mermaid PFDs** referenced in the PFD workbook (`PFD:` rows) are empty.

## Inconsistencies found and how they are handled

| Topic | Source A | Source B | Handling |
|---|---|---|---|
| Phase numbering | PDF: P4 heel, P5 steam ramp, P6 gum induction, P7 cook, P8 silicate, P9 transfer, P10 silica, P11 PCC, P12 TiO₂+SLS, P13 RNCC+flavour, P14 de-aeration | PFD / Criticality / Breakdown (ISA-88): P4 charge+pre-heat, P5 gum induction, P6 cook, P7 silicate, P8 transfer, P9 silica+PCC, P10 TiO₂, P11 SLS, P12 RNCC, P13 flavour, P14 de-aeration | ISA-88 numbering used everywhere (3 of 4 documents, matches MES operation names). Cross-walk `knowledge.PDF_TO_ISA88`, see `docs/PHASE_MAP.md` |
| SG release limits | PDF: 1.580–1.660 (1.580 "critical QA lower spec limit") | PFD P14 / Criticality: 1.550–1.650 | Both kept; "in spec" requires both (1.580–1.650); the breached limit is named |
| pH nominal | PDF 9.68 | PFD / MES target 9.65 | 9.65 used (MES target), 9.68 recorded as alternative |
| RNCC transfer target | Recipe BOM 1,222 kg | MES transfer step 1,214 kg | Band 1,209.6–1,234.4 kg applied; discrepancy noted in Criticality P12 |
| PCC/RNCC mass readings | Weigh tank T-342: 1,093 / 1,215.5 kg (batch 04267) | Mixer load cell "Chalk Output": 574+580 = 1,154 / 1,147.5 kg | Weigh-tank value is the charged mass (`M06228.In.Actual` tag); mixer value kept as cross-check features `p9_pcc_mixer_kg`, `p9_pcc_transfer_diff_kg` |
| Sorbitol "Actual" in batch 04267 | Actual 558.5 kg vs target 1,099.85 | Actual 2 = 1,102.5 kg | Rule in `features.material_actual`: use Actual 2 when Actual deviates > 25 % and Actual 2 is within 10 % (flagged) |
| Phase-8 duration | PFD target 58 min (includes the 55-min vacuum/cooling run that overlaps phases 9–13) | Batch 04267: transfer window 9.3 min | Operative definitions per phase (`features.DURATION_DEF`); long-running drive records are separate features |
| Component densities for ρ_ideal | PDF gives chalk, TiO₂, sorbitol-70, water/actives (1,000–1,050), silica | No density for salts, gums, silicate solution, SLS, flavour, benzyl alcohol | One calibrated effective density (1,199.7 kg/m³) so the nominal recipe reproduces the documented 1.6200 g/cc; flagged as calibration in `knowledge.py` |
| Hydration proxy | PDF: anchor motor current 18 → 34 A as in-line viscometer | Not in the MES export | Not used; listed as a feature to add when exported |

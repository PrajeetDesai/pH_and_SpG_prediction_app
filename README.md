# CDC Batch Twin — phase-wise prediction of final pH & specific gravity

A runnable digital twin for the 5,200 kg Colgate Dental Care (CDC) compounding train (T-133 gel kettle → T-153 Liyuan
vacuum mixer → T-141 drop tank). **Quick start: Windows `run.bat`, macOS/Linux `./run.sh` — see `START_HERE.md`.**

Upload the MES step export of a running batch as a ZIP and get, for every phase completed so far:

* predicted **final pH** and **final specific gravity** with 90 % / 50 % intervals, the documented physics prior next to
  the ML value, and the top drivers of the prediction;
* the batch's position in the 14-phase ISA-88 sequence, progress %, and the equipment schematic in its current state;
* a **Golden Batch comparison** (robust z and P05–P95 position of every phase variable, documented bands shown separately);
* **quality / time / process anomalies**, each with phase, observed, expected, severity, evidence level (documented rule ·
  statistical · data quality), reason, recommended investigation and source document;
* actual-vs-predicted evaluation once the in-process pH / SG checks are present or entered;
* a **plant calibration** that learns from every real batch with a known result (leave-one-out, shrunk), a **history**
  of all uploads with charts, an animated **processing walk** through the 14 phases with real compute times, and
  illustrated, plain-language **phase pages** for people who do not know the process.

> **Training data — read `docs/MODEL_CARD.md`.** The shipped models are trained on the real MES export of 1,466
> batches (June–September 2026) with measured final pH / SG, validated by batch-grouped CV, a chronological hold-out and an
> independent 15-batch test set. Besides the step records the models use the **recent plant history** (measured results of the
> preceding batches), which carries the slow raw-material / probe drift the step data cannot see. Retraining is one command (below).

![dashboard](docs/screenshots/v4_twin.png)

## 1. Install & run

| | |
|---|---|
| Windows | double-click **`run.bat`** |
| macOS / Linux | **`./run.sh`** |
| manually | `python -m venv .venv` · activate · `pip install -r requirements.txt` · `python app/server.py` |

Python ≥ 3.10. The launchers create `.venv`, install the requirements, train the models only if `models/` is empty, and
open **http://127.0.0.1:8050**. Trained artifacts are included, so the first start is quick. Everything runs offline
(the page tries two Google fonts and falls back to system fonts).

## 2. Pages

| Page | What it shows |
|---|---|
| Home | purpose, animated process train, latest result, calibration/history counters, the 8 analysis steps |
| Analyse a batch | drag-and-drop upload or a bundled sample → processing overlay that walks phase 1 → 14 with the real compute time of each step |
| Live twin | stateful schematic (vessel fill = mass charged, active vessel, live transfer lines), 14-phase rail with operative durations, predicted pH/SG tiles with spec bars and 90 % bands, trend by phase, replay |
| Predictions | drivers of the prediction (with documented directions), actual vs predicted by phase, entry of measured results, plant-calibration state |
| Anomalies · Golden comparison · Data validation | for the current batch |
| All 14 phases → Phase n | illustrated page per phase: what happens / why it matters / what can go wrong, recipe, interlocks, the batch's values vs documented bands, phase anomalies, golden rows |
| History | every upload: time, file, batch, phase, progress, predictions with bands, actuals, anomaly counts, status; charts of predicted vs actual; reopen, enter actuals, include/exclude from calibration, delete |
| Model & validation | model card: per-phase accuracy of the selected model vs baselines and the physics-constrained model, interval kind and coverage, monotonic constraints, calibration |
| How it works | the 8 steps, glossary, upload format, running locally |

Command line, no server:

```bash
python scripts/predict_zip.py data/sample_upload/sample_real_batch_04267.zip
python scripts/predict_zip.py my_batch.zip --json result.json --actual-ph 9.72 --actual-sg 1.619
```

## 3. Upload format

A ZIP (or a single `.xlsx` / `.csv`) with one or more batch exports in the layout of `Batch_04267_Timings`:

| Step | Unit Code | Unit / Equipment | Procedure (Phase/Material) | Operation | Category | Start Time | End Time | Duration (min) | Target | Actual | Actual 2 | UOM | Stage # |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

* Header aliases are recognised (`Batch ID`, `Start`, `Setpoint`, `Value`, … see `cdc_twin/ingest.py::ALIASES`).
  Required: a unit code or name, the step/material column, start time and actual.
* Batch id from a `Batch ID` column, a title row like `… Batch 04267 (Train INOCM3, Lot …)`, the sheet name or the file name.
* Train-1 tags (T-131…) and Train-3 MES codes (M3331 / T-331…) are both understood.
* Unsupported files are listed as *ignored*; unsafe ZIP members (path traversal, zip bombs) are rejected. There is no limit on
  the number of files or the size of an upload: a whole plant history can be uploaded as one ZIP.
* MES exports (one folder per batch with `Batch Raw Details-*.csv` and `Batch Time Detail-*.csv`) are understood directly.
  A zipped export folder (one folder around all the batch folders) is split into its batches; every batch gets its own
  History entry. On the plant PC this takes about 3 s per batch, so a 1,484-batch export takes a bit over an hour.
* An upload that gives no batch keeps no copy of its file. `python scripts/compact_history.py` lists older failed
  uploads that still hold one; `--delete` removes them and shrinks `data/history.db`. Deleting an upload on the
  History page gives its space back too.
* A running batch is simply an export truncated at the current time (records still running have no end time).

Sample uploads in `data/sample_upload/`:

| file | what it shows |
|---|---|
| `sample_real_batch_04267.zip` | the real complete batch from the attachments (pH 9.78, SG 1.62) |
| `sample_synthetic_complete.zip` | a synthetic complete batch with in-process checks |
| `sample_in_progress_phase6.zip` | a batch stopped during gel cooking (phases 7–14 pending) |
| `sample_in_progress_phase11.zip` | a batch stopped after SLS dosing |
| `sample_multi_batch.zip` | three batches at different stages in one ZIP (xlsx + csv + an ignored txt) |
| `sample_bad_data.zip` | broken timestamps, duplicates, a missing silicate actual, an unmappable csv, a png |

## 3b. Live database (second way in)

Besides uploading files, the dashboard can read the batches straight from the plant's MES batch-history database and
predict while a batch runs: **Upload batch → Live database**.

* **What it reads** — the same five tables that are in an export: batch header (`BatchIdLog`), material charges
  (`MaterialInput`), transfers (`MaterialOutput`), process parameters (`ProcessVar`) and the event log (`BatchDetail`).
  Table names, schema and the check interval can be changed under *Advanced*. Column names are matched loosely
  (`Unit_or_Connection` = `UnitOrConnection`, `Action_CD` stands in for `Code`, …).
* **How** — `cdc_twin/livedb.py` turns the rows back into the export CSV files, so a live batch goes through exactly
  the same analysis as an upload (models and rules unchanged). The newest batches (default 3) are checked every
  60 s; a batch is analysed again only when its tables changed, and it keeps **one** history entry that is updated in
  place. The open batch page refreshes by itself.
* **Connection** — SQL Server through ODBC (`pyodbc`, ODBC Driver 17/18): Windows sign-in (recommended) or a SQL
  login; or any database through an ODBC connection string. Ask IT for a **read-only** login (`db_datareader`): the
  dashboard only sends the `SELECT` statements written in `livedb.py`, but the database decides what a login may do.
* **Password** — never written to disk (`data/live_db.json` holds the settings without it). It is kept in memory while
  the server runs; for an automatic start after a restart set the environment variable `CDC_LIVE_PASSWORD`.
* **Safety** — table / column names are checked and quoted, values are passed as parameters, and the live endpoints
  refuse requests sent by other web sites.
* **Demo** — *Database: Demo database → Start the live demo* copies real batches from the history into
  `data/live_demo.db` and plays one of them as if it were running now (also `python scripts/live_demo_db.py build|play`).
* The plant system's *Phase timings* summary is not part of the MES database; without it the prediction differed by at
  most 0.011 pH and 0.001 SG on four test batches (it can be mapped too if the database has it).

## 3c. Login

The login is **off until the first account exists**, so the dashboard opens as before. To turn it on, open the
dashboard **on the server computer itself** and click **Log in → Create the admin account**. After that, every page and
every `/api` call needs a login, and the admin adds the other people under their own name in the top bar.

* **Roles** — `admin`: everything, plus the accounts, the live-database settings and deleting batches. `user`:
  everything else.
* **Storage** — `data/users.json`, next to the history database, holds the accounts. A password is stored only as a
  salted PBKDF2-SHA256 hash. `data/session.key` signs the login cookie, which is HttpOnly and SameSite=Lax. With
  *Keep me logged in* the cookie lasts 30 days; without it, it lasts until the browser closes.
* **Safety** —
  * A new password or a removed account ends that account's open sessions.
  * After 5 wrong passwords, logins from that address and for that name wait 60 s.
  * Other web sites cannot post to the dashboard.
  * The first account can only be made from the server computer (127.0.0.1).
* **Forgot the admin password / manage from the command line** (on the server computer):
  `python scripts/users.py list | add <name> [--admin] | reset-password <name> | make-admin <name> | remove <name> | off`
  (`off` removes all accounts, which switches the login off again).

## 3d. AI assistant C.A.D.I. (chat)

The green **Ask C.A.D.I.** button at the bottom right opens a chat with C.A.D.I. (Colgate Anomaly & Digital-twin Intelligence). It answers questions about the stored batches, this
website and the project, and about files that are added to the chat.

* **How it answers** — it uses Claude Opus 5.5 (`claude-opus-5-5`) through the official `anthropic` SDK, with
  streaming, adaptive thinking at effort `high`, and the server-side refusal fallback (`fallbacks="default"`).
  * The system prompt holds the rules against guessing, the website's own rules (verdict, anomaly
    score), START_HERE, this README and the 14 steps. It is prompt-cached.
  * Every number about a batch comes from read-only tools that run on this server over the history database, the
    same stored results the pages show: `list_batches`, `get_batch`, `get_anomalies`, `get_step`,
    `compare_with_ideal`, `get_overview`, `get_model_accuracy` and `lookup_reading`.
  * When the data does not hold the answer, it says so. It cannot change anything in the dashboard.
* **Files** (📎, drag and drop, or paste) — the files are read on the server (`cdc_twin/chatfiles.py`):
  * Pictures go to Claude as images; large or unusual formats are converted or scaled down first.
  * PDF goes as a document.
  * Word `.docx`, PowerPoint `.pptx`, Excel, CSV, JSON, code and text go as their text.
  * ZIP is opened and the files inside are read.
  * **Audio** becomes a transcript with time stamps. The transcript is made locally by `faster-whisper` (model
    "small", about 460 MB, downloaded once to `data/speech_model/`), so the sound itself never leaves the server.
  * **Video** becomes 12 still frames plus a transcript of its sound.
  * Old `.doc`/`.ppt` files and programs are refused with a reason. A file that is too long is cut, and the chat
    says so.
* **API key** — set the environment variable `ANTHROPIC_API_KEY` on the server, for example
  `setx ANTHROPIC_API_KEY sk-ant-...`, then restart. Alternatively an admin can paste the key in the chat window (⚙).
  A pasted key is kept in memory only, never written to disk. When the login is off, only the server computer
  itself can set the key.
* **Privacy** — the question, the parts of the batch data the answer needs, and the added files (or their text) are
  sent to Anthropic's API. The chat window says so. Conversations stay in the server's memory for at most 6 hours
  of no use.
* **Without an Anthropic key** (`cdc_twin/chatlocal.py`) — the order is: Anthropic (when a key is set), then the local
  Ollama model at `localhost:11434`, then offline. Set the order with `LLM_PROVIDER=auto|anthropic|ollama|offline` and
  the local model with `OLLAMA_MODEL`. The default local model is `llama3.2:3b`; `-cloud` models are never used.
  * Fixed questions are always answered by code from the stored data, whichever brain is chosen: batch result,
    failed batches, pH/SG range, anomalies, step info, greetings, and the dashboard's own words (quality / time
    anomaly, likely range, verdict, pH, SG, the 14 steps).
  * Every other question goes to the model, in any language; the answer is always in English. Facts about the plant
    come only from the stored data ("This is not in the data." otherwise); general questions are answered from the
    model's own knowledge.
  * The local model gets the data as short sentences, not JSON. The open batch always comes first, and the model reads
    it ahead when the chat window opens (and once at server start). Ollama keeps the start of the last prompt in
    memory, so only the new question has to be read.
  * On Windows the dashboard puts Ollama's engine (`llama-server.exe`) at below-normal priority while it works. Ollama
    starts it above normal, and on a PC with no graphics card that froze the browser (clicks, the chat's close
    button, the page swipe) until the answer was done. Set `OLLAMA_PRIORITY=keep` to leave the priority alone.
  * With Ollama nothing leaves this computer.
  * On this server's CPU (Xeon X3430, no AVX) the model reads about 3 words per second and writes about 1.5.
    * A question about the open batch or a general question: the first words come after about 5–20 s.
    * A question about another batch: about 2 minutes, because that batch's data must be read first.
  * `qwen3:4b` was tried first and dropped: it wrote its reasoning into the answer.
* **Guards** — the chat needs a login when the login is on. Other web sites cannot use it. Each person sees only
  their own chats and files.

## 4. Interpreting a result

* **Banner** — data mode (uploaded records, no live feed), which data the models were trained on, and the plant
  calibration in force (offset and number of real batches; the batch being analysed never calibrates itself).
* **Batch strip** — current phase, progress (% of the 295-min target cycle, duration-weighted) and the phases completed,
  anomaly status, prediction reliability (ok / degraded / unreliable with the reason), *Replay phases* (steps through
  the phases actually present in the upload — no values are fabricated) and a phase slider.
* **Schematic** — vessels fill with the share of recipe mass charged; the active vessel is outlined; transfer lines are
  drawn only for transfers in the data (faint = pending). Values printed in the vessels are recorded gate values.
  Hover a vessel for everything recorded there. The 14-phase rail shows completed ✓ / active / pending, the operative
  duration vs target, and anomaly dots.
* **Prediction tiles** — value, 90 % interval, specification bar (green = in spec), the selected model with its
  cross-validated RMSE / R², the physics prior (pH: 9.65 + 0.082 × silicate deviation once dosed; SG: ρ_ideal × (1 − air))
  and, when known, the actual value and the error. Before phase 7 the pH tile says it is using the prior because no
  pH information exists yet — this is intended.
* **Trend charts** — prediction by phase with the 90 % band and the specification band; the actual value as a dashed line.
* **Anomalies** — filter by category/severity. *documented rule* = a limit or interlock from the recipe documents;
  *statistical* = unusual relative to the Golden envelope (not a confirmed fault); *data quality* = problems in the export.
* **Golden comparison** — every variable through the current phase vs the envelope (median, robust SD, P05–P95) and vs
  its documented band.
* **Phase detail** — the phase's objective, materials, interlocks, recorded values, physics state and the prediction drivers.
* **Actual vs predicted** — enter measured values; the batch is re-evaluated and the error by phase is tabulated.
* **Data validation** — files, column mapping, data-quality checks, phase-mapping notes and the mapped records.
* **Model & limits** — the model card tables (also in `docs/MODEL_CARD.md`).

## 5. Retrain on your own history

```bash
python scripts/train.py --data /path/to/history.zip --label "plant-history-2026"   # ZIP, folder of files, folder of MES batch folders
python scripts/train.py --data /path/to/export_dir --exclude 3533,3597             # keep named batches out of training (test set)
python scripts/write_model_card.py                                                 # refresh docs/MODEL_CARD.md
pytest -q tests/
```

Training needs ≥ 20 labelled batches (final PHC/SPG records). It builds the feature table (batch × phase), the Golden
envelope from in-spec batches, trains and compares mean / physics / ridge / random-forest / gradient-boosting /
physics-hybrid models per phase and target with batch-grouped 5-fold CV plus a chronological hold-out, keeps the best
by CV RMSE, derives interval quantiles from out-of-fold residuals and reports MAE / RMSE / R² / coverage per phase.
The batches in `models/training_feature_table.csv` never feed the plant calibration: the model has already seen them, so
their errors are close to zero and would hide the real bias on new batches.

To regenerate the synthetic demonstration data: `python scripts/generate_demo_data.py --n 240`.

## 6. Model (v2)

Per phase and target the candidates are: mean · documented-physics prior · ridge · random forest · gradient boosting ·
**physics-constrained gradient boosting** (monotonic constraints in the documented directions, `model.DOC_DIRECTIONS`) ·
hybrids (physics prior + ML residual). Selection by batch-grouped 5-fold CV RMSE; chronological hold-out reported.
Intervals: global OOF residual quantiles or conditional quantile bands, whichever is better calibrated on the hold-out.
**Plant calibration** (`cdc_twin/calibration.py`): offset = Σ(actual − raw model)/(n+1) from real batches with known
results, interval widened to the residual spread from n ≥ 3, leave-one-out, synthetic samples excluded. SG actuals are
compared at the MES 2-decimal resolution (±0.005).

## 7. Project layout

```
cdc_twin/            python package
  knowledge.py       14 phases, materials, bands, interlocks, CQAs — every number cites its source document
  ingest.py          ZIP safety, file discovery, column mapping, data-quality validation
  phase_mapping.py   MES records → 14 phases, batch status, progress
  features.py        leakage-safe per-phase features, operative durations, FEATURE_DOC
  physics.py         documented physics: rho_ideal, SG = rho_ideal(1-eps_air), pH silicate lever, spec checks
  golden.py          Golden Batch envelope and live comparison
  anomaly.py         quality / time / process / data-quality anomaly rules
  model.py           training, batch-grouped validation, constrained GBM, intervals, artifacts, driver attribution
  calibration.py     adaptive plant calibration from real results (leave-one-out, shrunk)
  history.py         SQLite history of uploads / results / actuals (data/history.db)
  explain.py         plain-language phase explanations + illustration parameters
  predict.py         end-to-end analysis engine with per-phase progress events (used by the app and the CLI)
  synth.py           synthetic demonstration generator (clearly labelled)
app/server.py        Flask API (job-based analysis with progress polling, history, calibration) + dashboard
app/static/index.html  the dashboard: routed single-page app, vanilla JS, inline SVG, no CDN dependency
app/static/fonts       Inter, Space Grotesk and JetBrains Mono, served locally (SIL Open Font Licence, licence files next to them)
app/static/vendor      licence of the Lucide icons (ISC) whose drawings are copied into index.html
run.bat · run.sh · START_HERE.md   one-click start
scripts/             build_reference.py · generate_demo_data.py · train.py · predict_zip.py · write_model_card.py · screenshot_dashboard.py
data/raw             the four source workbooks;  data/reference  real batches & capability bands extracted to csv
data/demo            synthetic history (zip);  data/sample_upload  sample ZIPs
models/              trained artifacts, metrics, golden envelope, feature docs
docs/                DATA_INVENTORY.md · PHASE_MAP.md · MODEL_CARD.md · screenshots/
tests/               pytest suite (ingest, mapping, no-leakage, physics, anomalies, synthetic round-trip, engine)
```

## 8. Design notes

* **Phase numbering** follows the ISA-88 workbooks (PFD / Criticality / Breakdown); the PDF's numbering is cross-walked
  in `docs/PHASE_MAP.md`.
* **No leakage**: features for phase k are computed from records of phases ≤ k only; PHC / SPG are labels, never inputs;
  training is split by batch, never by row. `tests/test_pipeline.py::test_no_leakage_from_future_phases` enforces it.
* **Documented vs learned**: only two quantitative relations exist in the sources (0.082 pH/kg silicate; SG = ρ_ideal(1−ε));
  they are the physics priors. Every other documented effect is a constraint/warning, and its magnitude is learned.
* **Statistically unusual ≠ fault**: the evidence level is attached to every anomaly and shown in the UI.
* **Missing data is never silently valid**: missing inputs are listed, the reliability pill degrades, durations of
  running phases are undefined, and ingest errors make the prediction *unreliable*.

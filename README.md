# Colgate Anomaly Detection — pH & SG prediction for toothpaste batches

A web dashboard that predicts the **final pH** and the **final specific gravity (SG)** of a Colgate Dental Care (CDC)
toothpaste batch **while the batch is still being made**, and points out **quality and time anomalies** step by step.

It follows the 5,200 kg CDC compounding train (T-133 gel kettle → T-153 Liyuan vacuum mixer → T-141 drop tank) through
its 14 ISA-88 production steps. You upload the batch export from the plant's MES (or connect the MES database directly);
after every finished step the system predicts the final quality, shows how sure it is, and compares the batch with the
plant's ideal batch.

![Batch result page](docs/screenshots/v6_result.png)

---

## Contents

1. [Features](#features)
2. [Screenshots](#screenshots)
3. [Technologies](#technologies)
4. [Installation](#installation)
5. [Running the application](#running-the-application)
6. [How it works](#how-it-works)
7. [Pages of the dashboard](#pages-of-the-dashboard)
8. [Upload format](#upload-format)
9. [Live database](#live-database)
10. [Login](#login)
11. [AI assistant C.A.D.I.](#ai-assistant-cadi)
12. [Model and accuracy](#model-and-accuracy)
13. [Retraining on your own history](#retraining-on-your-own-history)
14. [Tests](#tests)
15. [Project layout](#project-layout)
16. [Design notes](#design-notes)

---

## Features

**Prediction**
- Final **pH** and **SG** predicted after every one of the 14 steps, with a likely range (90 % interval).
- A documented **physics prior** next to the machine-learning value, and the **top drivers** of each prediction.
- **Plant calibration** that learns from every real batch with a known lab result (leave-one-out, shrunk), so the
  predictions follow slow drift in raw materials and probes.
- **Actual vs predicted**: enter the lab result and the batch is re-evaluated, with the error shown step by step.

**Anomaly detection**
- **Quality anomalies**: ingredient amounts, temperatures, vacuum and the predicted pH / SG, each compared with the
  plant's ideal batch and given a score (100 or more = anomaly, 50–99 = worth a look).
- **Time anomalies**: how long each step took compared with the ideal batch.
- Rule-based checks from the recipe documents (limits, interlocks) and **data-quality** checks on the export itself,
  each with its evidence level, so "statistically unusual" is never shown as a confirmed fault.

**Dashboard**
- **Batch result** with pH / SG gauges, the verdict (success / fail) and "What to look at first".
- **Live view**: a drawing of the plant's tanks with the batch moving through them, a 14-step rail and **play back**
  of the batch step by step.
- **The 14 steps**: an illustrated, plain-language page for every step, for people who do not know the process.
- **Batch performance list** and **history** of every upload, with search, charts and re-analysis.
- Upload of a ZIP, Excel or CSV export (drag and drop, several files, or a whole plant history at once).
- Direct connection to the plant's **MES database** (SQL Server through ODBC), read-only.
- **C.A.D.I.**, an AI chat that answers questions about the stored batches and about files added to the chat.
- Optional **login** with admin and user roles.
- Dark and light theme, works on desktop, tablet and phone, runs fully offline (fonts and icons are local).

## Screenshots

| Home | Live view |
|---|---|
| ![Home](docs/screenshots/v6_home.png) | ![Live view](docs/screenshots/v6_live_view.png) |
| **Quality anomalies** | **Manage past batches** |
| ![Quality anomalies](docs/screenshots/v6_anomalies.png) | ![History](docs/screenshots/v6_history.png) |

## Technologies

| Part | Technology |
|---|---|
| Language | Python 3.10 or newer (developed on 3.12) |
| Web server / API | Flask |
| Data processing | pandas, NumPy, openpyxl (Excel) |
| Machine learning | scikit-learn (ridge, random forest, gradient boosting, monotonic-constrained gradient boosting), joblib |
| Storage | SQLite (`data/history.db`) for uploads, results and lab values |
| Live database | pyodbc (SQL Server through ODBC Driver 17 / 18) |
| AI assistant | Anthropic Claude API (`anthropic` SDK) · local Ollama model as fallback · faster-whisper (speech-to-text) · Pillow (images) |
| Front end | one single-page app (`app/static/index.html`): plain JavaScript, inline SVG charts, no build step, no CDN needed |
| Fonts and icons | Inter, Space Grotesk, JetBrains Mono (served locally, SIL Open Font Licence) · Lucide icons (ISC) |
| Tests | pytest |

## Installation

You need **Python 3.10 or newer** and **Git**.

```bash
git clone https://github.com/prajeet-desai-ssm/pH_and_SpG_prediction_app.git
cd pH_and_SpG_prediction_app
```

**Easiest — one-click launchers** (they do the installation for you, see the next section).

**Manual installation**

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

`requirements.txt` holds everything. Some packages are only needed for one feature, and the dashboard works without them:
`pyodbc` (live database), `anthropic` (Claude in the chat), `pillow` and `faster-whisper` (pictures, audio and video in
the chat). `faster-whisper` downloads its speech model (about 460 MB) the first time an audio file is added to the chat.

The trained models are included in `models/`, so no training is needed before the first start.

## Running the application

| System | How |
|---|---|
| Windows | double-click **`run.bat`** |
| macOS / Linux | **`./run.sh`** |
| Manually | activate `.venv`, then `python app/server.py` |

The launchers create `.venv`, install the requirements, train the models only if `models/cdc_models.joblib` is missing,
start the server and open **http://127.0.0.1:8050** in the browser. Close the window (or press Ctrl+C) to stop it.

On the first start a new, empty history database (`data/history.db`) is created with the bundled reference batches.
Click **Upload batch** and choose one of the sample files to see a full analysis.

**Server options**

| Option | Default | Meaning |
|---|---|---|
| `--port` | `8050` | port of the web server |
| `--host` | `127.0.0.1` | `0.0.0.0` makes the dashboard reachable from other computers and phones on the network (the firewall must allow the port; turn the login on first) |
| `--db` | `data/history.db` | history database |
| `--models` | `models/` | folder with the trained models |
| `--no-browser` | off | do not open the browser |
| `--debug` | off | Flask debug mode |

Example: `python app/server.py --port 8052 --no-browser`

**Environment variables (all optional)**

| Variable | Use |
|---|---|
| `ANTHROPIC_API_KEY` | key for Claude in the chat |
| `LLM_PROVIDER` | `auto` (default), `anthropic`, `ollama` or `offline` |
| `OLLAMA_MODEL` | local model for the chat, default `llama3.2:3b` |
| `CDC_LIVE_PASSWORD` | password of the live-database login, for an automatic start |

**Command line, without the server**

```bash
python scripts/predict_zip.py data/sample_upload/sample_real_batch_04267.zip
python scripts/predict_zip.py my_batch.zip --json result.json --actual-ph 9.72 --actual-sg 1.619
```

## How it works

```mermaid
flowchart LR
    A["Batch export<br/>ZIP · Excel · CSV"] --> C["1. Read and check"]
    B[("Plant MES database")] --> C
    C --> D["2. Map records to<br/>the 14 steps"]
    D --> E["3. Features per step<br/>+ recent plant history"]
    E --> F["4. Predict final pH and SG<br/>+ likely range"]
    D --> G["5. Anomaly detection<br/>vs the ideal batch"]
    F --> H[("History<br/>SQLite")]
    G --> H
    H --> I["Dashboard"]
    H --> J["C.A.D.I. chat"]
```

1. **Read and check** (`cdc_twin/ingest.py`) — the upload is opened safely (path traversal and zip bombs are refused),
   every table is recognised by its columns, and the data is checked for broken timestamps, duplicates and missing values.
   The live database gives the same tables (`cdc_twin/livedb.py`), so both ways in share one analysis.
2. **Map to the 14 steps** (`cdc_twin/phase_mapping.py`) — every MES record is placed in one of the 14 ISA-88 steps;
   the batch status (finished or running) and the progress are worked out.
3. **Features** (`cdc_twin/features.py`) — for step *k* only records of steps 1…*k* are used (no look into the future).
   The measured results of the preceding batches are added, because they carry the slow raw-material and probe drift.
4. **Predict** (`cdc_twin/predict.py`, `cdc_twin/model.py`) — the model of the current step predicts the final pH and SG
   with a 90 % interval. The documented physics (`cdc_twin/physics.py`) is shown next to it, and the plant calibration
   (`cdc_twin/calibration.py`) corrects the remaining offset.
5. **Anomalies** (`cdc_twin/ttanomaly.py`, `cdc_twin/anomaly.py`, `cdc_twin/golden.py`) — every value and every step time
   is compared with the plant's ideal batch (`models/tt_baseline.json`) and scored; the recipe rules and data-quality
   checks are added.
6. **Store and show** (`cdc_twin/history.py`, `app/server.py`) — the result is stored in the SQLite history and shown in
   the dashboard. The chat reads the same stored results through read-only tools.

The analysis runs as a background job; the page follows its progress step by step.

## Pages of the dashboard

| Page | What it shows |
|---|---|
| Home | what the system does, the latest batch with its pH / SG gauges, a way to start |
| Batch result | verdict, lab result vs prediction for pH and SG, number of anomalies, confidence, "What to look at first" |
| Anomaly Detection | **Quality anomalies** and **Time anomalies**: biggest deviations, a full table with score, ideal and difference |
| The 14 steps | one page per step: what happens, why it matters, what can go wrong, the batch's values |
| Live view | plant drawing with the tanks, step rail, pH / SG gauges, how the prediction changed, play back |
| Prediction details | drivers of the prediction, actual vs predicted by step, entry of lab results, calibration |
| Batch performance list | all batches with their results, filters and search |
| Manage past batches | every upload: re-open, enter lab values, include / exclude from calibration, delete |
| File check | files, column mapping and data-quality checks of the upload |
| Model details | model card: accuracy per step, intervals, calibration |
| Help | the steps explained, a glossary, the upload format |

## Upload format

A ZIP (or a single `.xlsx` / `.csv`, or several tables together) with one or more batch exports in the layout of
`Batch_04267_Timings`:

| Step | Unit Code | Unit / Equipment | Procedure (Phase/Material) | Operation | Category | Start Time | End Time | Duration (min) | Target | Actual | Actual 2 | UOM | Stage # |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

- Header aliases are recognised (`Batch ID`, `Start`, `Setpoint`, `Value`, … see `cdc_twin/ingest.py::ALIASES`).
  Required: a unit code or name, the step / material column, start time and actual.
- Batch id from a `Batch ID` column, a title row like `… Batch 04267 (Train INOCM3, Lot …)`, the sheet name or the file name.
- Train-1 tags (T-131…) and Train-3 MES codes (M3331 / T-331…) are both understood.
- MES exports (one folder per batch with `Batch Raw Details-*.csv` and `Batch Time Detail-*.csv`) are read directly. A
  zipped export folder is split into its batches, and every batch gets its own history entry (about 3 s per batch).
- There is no limit on the number of files or the size of an upload.
- A running batch is simply an export cut off at the current time (records still running have no end time).
- Unsupported files are listed as *ignored*.

**Sample uploads** in `data/sample_upload/`:

| File | What it shows |
|---|---|
| `sample_real_batch_04267.zip` | a real complete batch (pH 9.78, SG 1.62) |
| `sample_synthetic_complete.zip` | a synthetic complete batch with in-process checks |
| `sample_in_progress_phase6.zip` | a batch stopped during gel cooking (steps 7–14 pending) |
| `sample_in_progress_phase11.zip` | a batch stopped after SLS dosing |
| `sample_multi_batch.zip` | three batches at different stages in one ZIP (xlsx + csv + an ignored txt) |
| `sample_bad_data.zip` | broken timestamps, duplicates, a missing silicate value, an unreadable csv, a png |

**Full plant export for testing** — `data/test_batches/CDC_AUG_FROM_3300_TO_4783.zip` (47 MB, 555 MB unpacked) is the
plant's MES export of batches 03300–04783: 1,484 batch folders from 16 June to 5 September 2026, trains INOCM1 and
INOCM3, each folder with the batch tables (`Batch Raw Details-*.csv`, `Batch Time Detail-*.csv`, quality and time
anomaly tables).

- **Test the dashboard** — *Upload batch* → choose the ZIP. Every batch becomes its own history entry; at about 3 s per
  batch the whole export takes a bit over an hour. To test a few batches, unzip it and upload the CSV files of one batch
  folder together.
- **Retrain** — unzip it first, then `python scripts/train.py --data <unzipped folder>/CDC_AUG_FROM_3300_TO_4783 --exclude 3533,3597`.
  An unzipped export folder is read on all CPUs and the duplicate folders are skipped
  (see [Retraining](#retraining-on-your-own-history)).
- **Note** — the shipped models were trained on this export (1,466 batches with a final pH / SG; the batches of the
  independent test were kept out), so its accuracy on these batches is not an independent test. Folders 03518, 03755
  and 04454 are copies of 03517, 03754 and 04455; one batch has a pH of 0.0 recorded by mistake.

## Live database

Besides uploads, the dashboard can read batches straight from the plant's MES batch-history database and predict while
a batch runs: **Upload batch → Live database**.

- **What it reads** — the five tables of an export: batch header (`BatchIdLog`), material charges (`MaterialInput`),
  transfers (`MaterialOutput`), process parameters (`ProcessVar`) and the event log (`BatchDetail`). Table names, schema
  and the check interval can be changed under *Advanced*; `data/live_config.template.json` shows all settings.
- **How** — the rows are turned back into export files, so a live batch goes through exactly the same analysis as an
  upload. The newest batches (default 3) are checked every 60 s, and a batch is analysed again only when its data changed.
- **Connection** — SQL Server through ODBC (`pyodbc`, ODBC Driver 17 / 18), with Windows sign-in or a SQL login, or any
  database through an ODBC connection string. Use a **read-only** login (`db_datareader`).
- **Password** — never written to disk; kept in memory while the server runs, or set `CDC_LIVE_PASSWORD`.
- **Demo** — *Database: Demo database → Start the live demo* plays a stored batch as if it were running now
  (also `python scripts/live_demo_db.py build|play`).

## Login

The login is **off until the first account exists**. To turn it on, open the dashboard **on the server computer itself**
and click **Log in → Create the admin account**. After that every page and every `/api` call needs a login.

- **Roles** — `admin`: everything, plus accounts, live-database settings and deleting batches. `user`: everything else.
- **Storage** — `data/users.json` (passwords only as salted PBKDF2-SHA256 hashes); `data/session.key` signs the
  HttpOnly, SameSite=Lax login cookie. Both files are created locally and are not part of the repository.
- **Safety** — 5 wrong passwords lock that address and name for 60 s; other web sites cannot post to the dashboard; the
  first account can only be made from the server computer.
- **Command line** (on the server computer):
  `python scripts/users.py list | add <name> [--admin] | reset-password <name> | make-admin <name> | remove <name> | off`

## AI assistant C.A.D.I.

**C.A.D.I.** (Colgate Anomaly & Digital-twin Intelligence) is the chat behind the **Ask C.A.D.I.** button. It answers
questions about the stored batches, the dashboard and the project, and about files added to the chat.

- **Brains, in order** — Claude (`claude-opus-5-5`, when `ANTHROPIC_API_KEY` is set) → a local Ollama model at
  `localhost:11434` (default `llama3.2:3b`) → offline fixed answers. Choose with `LLM_PROVIDER`.
- **No guessing** — every number about a batch comes from read-only tools over the history database (`list_batches`,
  `get_batch`, `get_anomalies`, `get_step`, `compare_with_ideal`, …). When the data does not hold the answer, it says so.
  Common questions (batch result, failed batches, anomalies, step info) are answered by code from the stored data.
- **Files** — pictures, PDF, Word, PowerPoint, Excel, CSV, JSON, text and ZIP; audio becomes a transcript made locally
  by `faster-whisper`, video becomes still frames plus a transcript.
- **Language** — questions may be in any language; answers are always in English.
- **Privacy** — with Claude, the question, the batch data the answer needs and the added files are sent to Anthropic's
  API (the chat window says so). With Ollama nothing leaves the computer. A pasted API key is kept in memory only.

## Model and accuracy

The shipped models are trained on the real MES export of **1,466 batches (June–September 2026)** with measured final pH
and SG. For every step and target, mean · physics prior · ridge · random forest · gradient boosting · physics-constrained
gradient boosting · hybrids are compared by batch-grouped 5-fold cross-validation, and the best is kept. A chronological
hold-out and an independent test set are reported.

Independent test on 15 batches kept out of training (prediction at the end of the batch):

| | pH | SG |
|---|---|---|
| Mean absolute error | 0.038 | 0.0022 |
| RMSE | 0.055 | 0.0030 |
| RMSE of always predicting the training mean | 0.092 | 0.0037 |
| Lab results inside the 90 % interval | 87 % | 87 % |

The full model card, with accuracy per step and the known limits, is in [`docs/MODEL_CARD.md`](docs/MODEL_CARD.md).

## Retraining on your own history

```bash
python scripts/train.py --data /path/to/history.zip --label "plant-history-2026"   # ZIP, folder of files, or folder of MES batch folders
python scripts/train.py --data /path/to/export_dir --exclude 3533,3597             # keep named batches out of training (test set)
python scripts/write_model_card.py                                                 # refresh docs/MODEL_CARD.md
pytest -q tests/
```

Training needs at least 20 batches with final pH / SG records (about 10 minutes). It builds the feature table
(batch × step), the ideal-batch envelope from in-spec batches, trains and compares the candidate models, derives the
intervals from out-of-fold errors and writes everything to `models/`. Restart the server afterwards.

To regenerate the synthetic demonstration data: `python scripts/generate_demo_data.py --n 240`.

## Tests

```bash
pytest -q
```

56 tests cover reading and checking uploads, step mapping, no data leakage from future steps, physics, anomalies, the
synthetic round trip, the analysis engine, the API, login, the live database and the chat.

## Project layout

```
app/
  server.py              Flask API (background analysis jobs, history, calibration, live DB, login, chat) + serves the dashboard
  static/index.html      the dashboard: single-page app, plain JavaScript, inline SVG
  static/fonts/          Inter, Space Grotesk, JetBrains Mono (local, with licences)
  static/vendor/         licence of the Lucide icons used in index.html
cdc_twin/                Python package
  knowledge.py           14 steps, materials, bands, interlocks, quality attributes, each with its source document
  ingest.py              upload safety, file discovery, column mapping, data-quality checks
  phase_mapping.py       MES records → 14 steps, batch status, progress
  features.py            per-step features without leakage, step durations, feature documentation
  physics.py             documented physics: ideal density, SG = ρ_ideal (1 − air), pH silicate lever, spec checks
  model.py               training, batch-grouped validation, constrained gradient boosting, intervals, drivers
  predict.py             end-to-end analysis engine with progress events (used by the app and the command line)
  calibration.py         plant calibration from real lab results
  golden.py              ideal-batch envelope and comparison
  ttanomaly.py           quality and time anomaly tables, scored against the plant's ideal batch
  anomaly.py             rule-based quality / time / process / data-quality anomalies
  history.py             SQLite history of uploads, results and lab values
  livedb.py              live MES database connection and demo player
  auth.py                accounts, password hashing, sessions
  assistant.py           C.A.D.I. with Claude and read-only tools
  chatlocal.py           C.A.D.I. with a local Ollama model or offline answers
  chatfiles.py           reading files added to the chat
  explain.py             plain-language step explanations
  synth.py               synthetic demonstration data (clearly labelled)
scripts/                 train.py · predict_zip.py · write_model_card.py · users.py · live_demo_db.py · export_static.py ·
                         build_tt_baseline.py · reanalyse_history.py · compact_history.py · generate_demo_data.py · …
models/                  trained models, metrics, ideal-batch baseline, feature table, feature documentation
data/raw/                the four source workbooks (process flow, step breakdown, criticality, ideal batch)
data/reference/          real batches and capability bands extracted to CSV
data/sample_upload/      sample uploads (see above)
data/test_batches/       full plant export of 1,484 batches for testing (ZIP, see above)
data/demo/               synthetic demonstration history
docs/                    MODEL_CARD.md · DATA_INVENTORY.md · PHASE_MAP.md · static_preview.html · screenshots/
tests/                   pytest suite
run.bat · run.sh         one-click start
START_HERE.md            short start guide
```

Not in the repository (created locally): `.venv/`, `data/history.db`, `data/users.json`, `data/session.key`,
`data/live_db.json`, `data/_uploads/`, `data/speech_model/`.

## Design notes

- **Step numbering** follows the ISA-88 workbooks (process flow / criticality / breakdown); the PDF's numbering is
  cross-walked in [`docs/PHASE_MAP.md`](docs/PHASE_MAP.md).
- **No leakage** — features for step *k* come from steps ≤ *k* only; final pH / SG are labels, never inputs; training is
  split by batch, never by row. `tests/test_pipeline.py::test_no_leakage_from_future_phases` enforces it.
- **Documented vs learned** — only two quantitative relations exist in the sources (0.082 pH per kg silicate;
  SG = ρ_ideal (1 − ε_air)); they are the physics priors. Every other documented effect is a constraint or a warning,
  and its size is learned.
- **Statistically unusual ≠ fault** — every anomaly carries its evidence level (documented rule · statistical · data quality).
- **Missing data is never silently valid** — missing inputs are listed, the prediction confidence drops, and reading
  errors make the prediction *unreliable*.
- The batches used for training never feed the plant calibration: the model has already seen them, so their errors
  would hide the real offset on new batches.

# Start here — CDC Batch Twin

## 1. What you need
* Windows 10/11, macOS or Linux
* Python 3.10 or newer — https://www.python.org/downloads/ (on Windows tick **Add python.exe to PATH**)
* No internet is needed to run it (the page only tries to load two Google fonts and falls back to system fonts).

## 2. Start it (one click)
| System | Do this |
|---|---|
| Windows | double-click **`run.bat`** |
| macOS / Linux | open a terminal in this folder and run **`./run.sh`** |

The first start takes a few minutes: it creates a private Python environment (`.venv`), installs the
requirements and — only if `models/cdc_models.joblib` is missing — trains the models on the bundled
demonstration history (~10 min). Then the browser opens **http://127.0.0.1:8050**.
Every later start takes a few seconds. Close the window (or press Ctrl+C) to stop.

## 3. Use it
1. **Home** — what the twin does, the latest result, the eight analysis steps.
2. **Analyse a batch** — drop a batch ZIP (or click a bundled sample). You watch the model walk through the
   14 phases with the real compute time of each step; then the live twin opens.
3. **Live twin** — schematic of the train with vessel fill levels, the phase rail, predicted final pH / SG with
   90 % bands and specification bars, trend by phase; *Replay phases* steps through the batch.
4. **Predictions** — drivers of the prediction, actual-vs-predicted by phase, enter the measured result
   (this trains the plant calibration for the next batches).
5. **Anomalies / Golden comparison / Data validation** — for the current batch.
6. **All 14 phases** — illustrated pages explaining each phase in plain words, with the documented limits and
   the current batch's values. The numbered buttons in the sidebar go straight to a phase.
7. **History** — every upload with time, phase reached, predictions, actuals, anomaly counts and charts;
   click a row to reopen it; untick *Calibrate* to exclude a batch from the plant calibration.
8. **Model & validation** — the model card (per-phase accuracy, intervals, constraints, calibration).
9. **How it works** — glossary, upload format, reading a result.

## 4. Upload format
A ZIP containing one xlsx/csv per batch in the layout of `Batch_04267_Timings`
(Step, Unit Code, Unit / Equipment, Procedure (Phase/Material), Operation, Category, Start Time, End Time,
Duration (min), Target, Actual, Actual 2, UOM, Stage #). Sample ZIPs are in `data/sample_upload/`.

## 4b. Live database (instead of uploading files)
1. Ask IT for: the **server name** (e.g. `PLANTSQL01\INBATCH`), the **database name** of the batch history and a
   **read-only** login — or use the Windows account of this computer.
2. Press **Upload batch → Live database**, fill them in and press **Test connection**: every table gets a ✓ or ✗.
3. Press **Save & go live**. A red **LIVE** sign appears at the top. The newest batches are checked every minute; when
   new records arrive the prediction is made again and the open batch page updates by itself.
4. **Stop live** switches it off. Uploading files keeps working all the time.
* No plant server at hand? Choose **Demo database → Start the live demo**: a real batch is played as if it were running now.
* The password is never saved. After a restart enter it again, or set the environment variable `CDC_LIVE_PASSWORD`.

## 4d. AI assistant C.A.D.I. (Colgate Anomaly & Digital-twin Intelligence)
1. One time on the server: set an Anthropic API key with `setx ANTHROPIC_API_KEY sk-ant-...` and restart the server.
   An admin can also paste the key in the chat window (⚙); a pasted key is lost when the server restarts.
2. Click **Ask C.A.D.I.** (bottom right) and ask, for example: "Batch 3766 nu result samjavo" or "Kaya batch Fail thaya?".
3. To ask about a file, add it with 📎 or drop it on the chat. Documents, Excel, PDF, pictures, sound and video
   files can be added. The first sound or video file takes about a minute, because the speech model is loaded.
* The assistant answers only from the stored batch data, the project documents and your files. When something is not
  in the data, it says so.
* Your question, the batch data needed for the answer and the files you add are sent to Anthropic's Claude.

## 4c. Login (optional)
1. The website works without a login until you switch the login on.
2. To switch it on, open the website **on the server computer**, click **Log in → Create the admin account** and choose
   a username and password.
3. From then on everybody needs a username and password. Click your name at the top right to add people (each one
   gets a first password), change your own password, or log out.
* If you forget the admin password, run `python scripts/users.py reset-password admin` on the server computer.
* To switch the login off again, run `python scripts/users.py off`.

## 5. Retrain on your real batch history
```
.venv\Scripts\activate            (Windows)      source .venv/bin/activate   (macOS/Linux)
python scripts/train.py --data path\to\history.zip --label "plant-history-2026"
python scripts/write_model_card.py
```
`--data` may be a ZIP, a folder of xlsx/csv files, or a folder with one MES export folder per batch
(like `CDC_AUG_FROM_3300_TO_4783`). `--exclude 3533,3597` keeps named batches out of training for an honest test.
Restart the app afterwards. Needs at least 20 batches with final pH / SG records. The shipped models were trained on
1,466 real batches (June–September 2026); `docs/MODEL_CARD.md` has the accuracy figures.

There is no limit on the size or number of files in an uploaded ZIP; a whole plant history (thousands of batch folders) can be
uploaded in one go and every batch is analysed in turn.

## 6. If something goes wrong
| Problem | Fix |
|---|---|
| "Python is not recognized" | install Python and tick *Add to PATH*, or run `py -3 app\server.py` |
| port 8050 already in use | `python app/server.py --port 9000` |
| browser does not open | open http://127.0.0.1:8050 yourself |
| "no trained models" warning | run `python scripts/train.py` (10 min) and restart |
| want a clean history | delete `data/history.db` (the two reference batches are re-created) |

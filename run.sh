#!/usr/bin/env bash
# ============================================================
#  Colgate Anomaly Detection - one-click start for macOS / Linux
#  ./run.sh   (first run: creates .venv, installs, trains if needed)
# ============================================================
set -e
cd "$(dirname "$0")"
PY=python3; command -v python3 >/dev/null 2>&1 || PY=python
if ! command -v $PY >/dev/null 2>&1; then echo "Python 3.10+ is required (https://www.python.org/downloads/)"; exit 1; fi
if [ ! -x ".venv/bin/python" ]; then echo "Creating the Python environment (.venv) ..."; $PY -m venv .venv; fi
# shellcheck disable=SC1091
source .venv/bin/activate
echo "Installing requirements ..."
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
if [ ! -f "models/cdc_models.joblib" ]; then
  echo "No trained models found - training on the bundled demonstration history (about 10 minutes) ..."
  python scripts/train.py
fi
echo; echo "Starting the Colgate Anomaly Detection at http://127.0.0.1:8050  (Ctrl+C to stop)"
python app/server.py "$@"

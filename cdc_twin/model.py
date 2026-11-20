"""
Phase-wise models for final pH and final SG, trained and validated by batch (never by row).

For every phase k (1..14) and every target the candidates are
    mean baseline | documented-physics prior | ridge | random forest | gradient boosting
    | physics-constrained gradient boosting (monotonic constraints in the documented directions)
    | hybrids: physics prior + (ridge | GBR | constrained GBR) on the residual
validated with GroupKFold(5) grouped by batch id plus a chronological hold-out (last 20 % of batches).
The model with the lowest CV RMSE is kept.

Uncertainty: two interval estimators are built for the kept model and the better-calibrated one is used
    (a) global OOF residual quantiles (5/25/75/95 %),
    (b) conditional quantile models (HistGradientBoosting, quantile loss) of the OOF residual -> heteroscedastic bands.
Coverage of both is measured on the hold-out and reported.

Artifacts: models/cdc_models.joblib (+ metrics.json, feature_importance.json)
"""
from __future__ import annotations
import json, pathlib, time, warnings
import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor, HistGradientBoostingRegressor
from sklearn.linear_model import Ridge, RidgeCV
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import GroupKFold
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.inspection import permutation_importance

from .features import feature_names_for_phase, feature_table, FEATURE_DOC
from .ingest import read_path, read_zip, IngestResult
from .phase_mapping import map_phases
from .knowledge import CQA

TARGETS = ("ph", "sg")
MIN_BATCHES_FOR_ML = 20
EXCLUDE_FEATURES = {"elapsed_min"}
LABEL_PLAUSIBLE = {"ph": (8.0, 11.0), "sg": (1.50, 1.70)}   # wider than any spec: only removes recording errors

# Documented directions used as monotonic constraints (+1: higher feature -> higher final value).
# Only relations whose DIRECTION is stated in the source documents are constrained; everything else is free.
DOC_DIRECTIONS = {
    "ph": {
        "p7_silicate_kg": +1, "p7_silicate_dev_kg": +1, "ph_prior": +1,      # [PFD] P7: +0.082 pH per kg silicate
        "p7_flush_kg": +1,                                                    # [PFD] P7: incomplete flush -> low pH
        "p1_sbc_kg": +1,                                                      # [PDF] 3.1 / [CRIT] P1: NaHCO3 alkalinity buffer
        "p2_arginine_kg": +1,                                                 # [PDF] 3.1 / [CRIT] P2: L-arginine alkaline buffer
        "prev_ph_ewma": +1, "prev_ph_last": +1, "prev_ph_mean5": +1,         # plant history: recent batches high -> this batch high
    },
    "sg": {
        "p14_hold_min": +1,                                                   # [PDF] checklist 5 / [CRIT] P14: short hold -> under-dense
        "p14_wav_actual_mmhg": -1, "p14_vsp_final_mmhg": -1,                  # deeper vacuum (more negative) -> more de-aeration
        "p11_wac_temp_c": -1, "p11_temp_margin_c": +1,                        # [CRIT] P11: hot SLS entraps air
        "p11_wav_mmhg": -1,                                                   # [CRIT] P11 rule 2: weak vacuum -> foam -> low SG
        "p8_wav_actual_mmhg": -1,                                             # [CRIT] P8 / G2: baseline vacuum for de-aeration
        "p9_wav_weakest_mmhg": -1,                                            # [CRIT] P9 rule 1
        "p5_wav_actual_mmhg": -1,                                             # [CRIT] P5: weak vacuum + high shear -> micro-foam
        "rho_ideal_proj": +1, "p9_pcc_total_kg": +1, "p12_rncc_kg": +1, "p10_tio2_kg": +1,   # [PDF] 3.2 density drivers
        "vacuum_flag_count": -1,                                              # [CRIT] 'Features' #3
        "prev_sg_ewma": +1, "prev_sg_last": +1, "prev_sg_mean5": +1,         # plant history
    },
}


# -----------------------------------------------------------------------------------------------
# data loading
# -----------------------------------------------------------------------------------------------
def _is_export_folder(p: pathlib.Path) -> bool:
    return p.is_dir() and any(("batch raw details" in f.name.lower() or "batch time detail" in f.name.lower())
                              for f in p.iterdir() if f.is_file())


def _load_export_dir(path: pathlib.Path, exclude_ids=None, verbose=True) -> IngestResult:
    """A directory holding one MES export folder per batch (as the plant export 'CDC_AUG_FROM_3300_TO_4783').
    Each folder is zipped in memory and parsed by ingest.read_zip, so the same code path as a dashboard upload is used."""
    import io, zipfile
    exclude = {str(int(x)) for x in (exclude_ids or []) if str(x).strip().isdigit()}
    frames, issues, files, seen = [], [], [], {}
    folders = sorted(p for p in path.iterdir() if _is_export_folder(p))
    t0 = time.time()
    for i, folder in enumerate(folders, 1):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in folder.iterdir():
                if f.is_file() and f.suffix.lower() == ".csv":
                    zf.write(f, f"{folder.name}/{f.name}")
        try:
            r = read_zip(buf.getvalue())
        except Exception as e:   # noqa
            files.append({"name": folder.name, "status": "error", "reason": str(e)}); continue
        if r.records.empty:
            files.append({"name": folder.name, "status": "ignored", "reason": "no records"}); continue
        bid = str(r.records["batch_id"].iloc[0])
        if bid.strip().isdigit() and str(int(bid)) in exclude:
            files.append({"name": folder.name, "status": "excluded", "batches": [bid]}); continue
        if bid in seen:     # a second export folder of the same batch would double every charge when merged
            files.append({"name": folder.name, "status": "duplicate", "batches": [bid], "reason": f"same batch as {seen[bid]}"}); continue
        seen[bid] = folder.name
        frames.append(r.records); issues += r.issues; files += r.files
        if verbose and (i % 100 == 0 or i == len(folders)):
            print(f"  loaded {i}/{len(folders)} folders ({time.time() - t0:.0f}s)", flush=True)
    rec = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return IngestResult(rec, issues, files, {"export": "directory of MES batch folders"})


def load_batches(path, exclude_ids=None) -> tuple[dict, IngestResult, dict]:
    """ZIP or directory or single file -> {batch_id: mapped records}, ingest result, mapping notes.
    A directory may hold xlsx/csv batch files or one MES export folder per batch.
    exclude_ids: batch ids to leave out (e.g. a held-out test set) when loading an MES export directory."""
    path = pathlib.Path(path)
    if path.is_dir() and any(_is_export_folder(p) for p in path.iterdir()):
        res = _load_export_dir(path, exclude_ids)
    elif path.is_dir():
        frames, issues, files = [], [], []
        for p in sorted(path.iterdir()):
            if p.suffix.lower() in (".xlsx", ".xlsm", ".csv") and not p.name.startswith("_"):
                r = read_path(p)
                frames.append(r.records); issues += r.issues; files += r.files or [{"name": p.name, "status": "parsed"}]
        rec = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        res = IngestResult(rec, issues, files, {})
    else:
        res = read_path(path)
    batches, notes = {}, {}
    for bid, g in res.records.groupby("batch_id", sort=False):
        m, n = map_phases(g)
        batches[bid] = m; notes[bid] = n
    return batches, res, notes


def training_table(batches: dict) -> pd.DataFrame:
    return feature_table(batches)


def _folder_feature_rows(folder: str):
    """Worker for export_feature_table: one export folder -> (batch_id, feature rows without context, status)."""
    import io, zipfile
    folder = pathlib.Path(folder)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in folder.iterdir():
            if f.is_file() and f.suffix.lower() == ".csv":
                zf.write(f, f"{folder.name}/{f.name}")
    try:
        r = read_zip(buf.getvalue())
        if r.records.empty:
            return None, None, {"name": folder.name, "status": "ignored", "reason": "no records"}
        bid = str(r.records["batch_id"].iloc[0])
        m, _ = map_phases(r.records)
        ft = feature_table({bid: m})
        return bid, ft, {"name": folder.name, "status": "parsed", "batches": [bid]}
    except Exception as e:   # noqa
        return None, None, {"name": folder.name, "status": "error", "reason": str(e)}


def export_feature_table(path, exclude_ids=None, n_jobs=None, verbose=True) -> tuple[pd.DataFrame, list]:
    """Feature table straight from a directory of MES export folders, one process per CPU.
    Same result as feature_table(load_batches(path)) but several times faster; duplicate folders of one batch are skipped."""
    import os
    from concurrent.futures import ProcessPoolExecutor
    from .features import add_recent_history
    path = pathlib.Path(path)
    exclude = {str(int(x)) for x in (exclude_ids or []) if str(x).strip().isdigit()}
    folders = [str(p) for p in sorted(path.iterdir()) if _is_export_folder(p)]
    n_jobs = n_jobs or max(1, (os.cpu_count() or 2))
    parts, files, seen, t0 = [], [], {}, time.time()
    with ProcessPoolExecutor(max_workers=n_jobs) as ex:
        for i, (bid, ft, info) in enumerate(ex.map(_folder_feature_rows, folders, chunksize=8), 1):
            if bid is not None and bid.strip().isdigit() and str(int(bid)) in exclude:
                info = {**info, "status": "excluded"}
            elif bid is not None and bid in seen:
                info = {**info, "status": "duplicate", "reason": f"same batch as {seen[bid]}"}
            elif ft is not None and len(ft):
                seen[bid] = info["name"]; parts.append(ft)
            files.append(info)
            if verbose and (i % 200 == 0 or i == len(folders)):
                print(f"  features for {i}/{len(folders)} folders ({time.time() - t0:.0f}s)", flush=True)
    ft = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    return (add_recent_history(ft) if len(ft) else ft), files


# -----------------------------------------------------------------------------------------------
# candidate models
# -----------------------------------------------------------------------------------------------
def _ridge():
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=3.0))


def _ridge_cv():
    """Ridge whose strength is chosen by efficient leave-one-out inside each training fold (stronger shrinkage when many
    inputs carry little signal, as in the later phases)."""
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), RidgeCV(alphas=np.logspace(-1, 4, 21)))


def _rf():
    return make_pipeline(SimpleImputer(strategy="median"),
                         RandomForestRegressor(n_estimators=200, min_samples_leaf=3, random_state=0, n_jobs=-1))


def _gbr():
    return make_pipeline(SimpleImputer(strategy="median"),
                         GradientBoostingRegressor(n_estimators=250, max_depth=3, learning_rate=0.05, subsample=0.8,
                                                   min_samples_leaf=4, random_state=0))


class MonoHGB:
    """HistGradientBoosting with monotonic constraints in the documented directions (NaN handled natively)."""
    def __init__(self, target, feats):
        dirs = DOC_DIRECTIONS[target]
        self.cst = [dirs.get(f, 0) for f in feats]
        self.feats = feats
        self.est = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_depth=4, min_samples_leaf=6,
                                                 l2_regularization=0.5, monotonic_cst=self.cst, random_state=0)

    def fit(self, X, y):
        self.est.fit(X[self.feats].values, y); return self

    def predict(self, X):
        return self.est.predict(X[self.feats].values)


class Physics:
    """Physics-only prior: pH from the documented silicate lever, SG from rho_ideal*(1 - eps_ref)."""
    def __init__(self, target):
        self.target = target; self.eps_ref = None; self.mean = None

    def fit(self, X: pd.DataFrame, y):
        self.mean = float(np.mean(y))
        if self.target == "sg":
            eps = 1 - np.asarray(y) / X["rho_ideal_proj"].values
            self.eps_ref = float(np.nanmedian(eps))
        return self

    def prior(self, X: pd.DataFrame):
        if self.target == "ph":
            p = X["ph_prior"].values.astype(float)
            return np.where(np.isnan(p), self.mean, p)
        rho = X["rho_ideal_proj"].values.astype(float)
        out = rho * (1 - self.eps_ref)
        return np.where(np.isnan(out), self.mean, out)

    def predict(self, X):
        return self.prior(X)


class Hybrid:
    """prior + ML on the residual (pH) or on the entrained-air-driven residual (SG)."""
    def __init__(self, target, base):
        self.target, self.base, self.phys = target, base, Physics(target)

    def fit(self, X, y):
        self.phys.fit(X, y)
        self.base.fit(X, np.asarray(y) - self.phys.prior(X))
        return self

    def predict(self, X):
        return self.phys.prior(X) + self.base.predict(X)


class Mean:
    def fit(self, X, y): self.m = float(np.mean(y)); return self
    def predict(self, X): return np.full(len(X), self.m)


ORDER = ["mean", "physics", "ridge", "ridge_cv", "hybrid_ridge", "rf", "gbr", "hgb_mono", "hybrid_gbr", "hybrid_hgb_mono"]


def candidates(target, feats):
    return {"mean": Mean(), "physics": Physics(target), "ridge": _ridge(), "ridge_cv": _ridge_cv(), "rf": _rf(), "gbr": _gbr(),
            "hgb_mono": MonoHGB(target, feats), "hybrid_ridge": Hybrid(target, _ridge()),
            "hybrid_gbr": Hybrid(target, _gbr()), "hybrid_hgb_mono": Hybrid(target, MonoHGB(target, feats))}


def make(name, target, feats):
    return candidates(target, feats)[name]


# -----------------------------------------------------------------------------------------------
# conditional quantile interval model (heteroscedastic)
# -----------------------------------------------------------------------------------------------
class QuantileBand:
    """Quantile models of the point model's residual as a function of X (fit on OOF residuals -> honest)."""
    def __init__(self, feats, alphas=(0.05, 0.25, 0.75, 0.95)):
        self.feats, self.alphas = feats, alphas
        self.models = {a: HistGradientBoostingRegressor(loss="quantile", quantile=a, max_iter=120, learning_rate=0.06,
                                                         max_depth=3, min_samples_leaf=10, random_state=0) for a in alphas}

    def fit(self, X, resid):
        for m in self.models.values():
            m.fit(X[self.feats].values, resid)
        return self

    def predict(self, X):
        out = {a: m.predict(X[self.feats].values) for a, m in self.models.items()}
        # enforce ordering of the quantiles
        lo, l25, h75, hi = out[0.05], out[0.25], out[0.75], out[0.95]
        l25 = np.minimum(l25, h75); lo = np.minimum(lo, l25); hi = np.maximum(hi, h75)
        return {0.05: lo, 0.25: l25, 0.75: h75, 0.95: hi}


# -----------------------------------------------------------------------------------------------
# training
# -----------------------------------------------------------------------------------------------
def _metrics(y, p):
    return dict(mae=float(mean_absolute_error(y, p)), rmse=float(np.sqrt(mean_squared_error(y, p))),
                r2=float(r2_score(y, p)) if len(np.unique(y)) > 1 else float("nan"), n=int(len(y)))


def _cov(y, lo, hi):
    return float(np.mean((y >= lo) & (y <= hi))) if len(y) else float("nan")


def train(ft: pd.DataFrame, out_dir, n_splits=5, holdout_frac=0.2, data_label="unknown", verbose=True, progress=None) -> dict:
    out_dir = pathlib.Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    ft = ft.copy()
    ft = ft[ft["ph"].notna() & ft["sg"].notna()]
    # implausible labels (a PHC record of 0.0, a mistyped SG) must not train or validate the model
    n_before = ft["batch_id"].nunique()
    ft = ft[ft["ph"].between(*LABEL_PLAUSIBLE["ph"]) & ft["sg"].between(*LABEL_PLAUSIBLE["sg"])]
    n_dropped_label = n_before - ft["batch_id"].nunique()
    if verbose and n_dropped_label:
        print(f"dropped {n_dropped_label} batches with implausible final pH/SG labels (outside {LABEL_PLAUSIBLE})", flush=True)
    # features that are never recorded in this export (e.g. no VAC/HEA records in the plant system) carry no information
    empty_feats = [c for c in ft.columns if c not in ("batch_id", "phase", "ph", "sg", "start_time") and ft[c].isna().all()]
    if verbose and empty_feats:
        print(f"ignoring {len(empty_feats)} features that are empty in the training data: {empty_feats}", flush=True)
    batches = ft.drop_duplicates("batch_id").sort_values("start_time")
    n_batches = len(batches)
    if n_batches < MIN_BATCHES_FOR_ML:
        raise ValueError(f"only {n_batches} labelled batches - at least {MIN_BATCHES_FOR_ML} are needed to train and validate by batch")
    n_hold = max(int(round(holdout_frac * n_batches)), 3)
    hold_ids = set(batches["batch_id"].iloc[-n_hold:])
    models, metrics, importance = {}, {"per_phase": {}, "summary": {}}, {}
    for k in range(1, 15):
        rows = ft[ft["phase"] == k]
        feats = [f for f in feature_names_for_phase(k) if f in rows.columns and f not in EXCLUDE_FEATURES and f not in empty_feats]
        X_all = rows[feats].astype(float)
        if len(rows) < MIN_BATCHES_FOR_ML:
            continue
        groups = rows["batch_id"].values
        gkf = GroupKFold(n_splits=min(n_splits, len(np.unique(groups))))
        folds = list(gkf.split(X_all, groups=groups))
        tr_mask = ~np.isin(groups, list(hold_ids)); te_mask = ~tr_mask
        for target in TARGETS:
            if progress:
                progress(k, target)
            y_all = rows[target].values.astype(float)
            res, oof_store, hold_store = {}, {}, {}
            for name in ORDER:
                oof = np.full(len(rows), np.nan)
                for tr, te in folds:
                    m = make(name, target, feats)
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        m.fit(X_all.iloc[tr], y_all[tr])
                    oof[te] = m.predict(X_all.iloc[te])
                res[name] = {"cv": _metrics(y_all, oof)}
                oof_store[name] = oof
                m = make(name, target, feats)
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    m.fit(X_all[tr_mask], y_all[tr_mask])
                hp = m.predict(X_all[te_mask])
                res[name]["holdout"] = _metrics(y_all[te_mask], hp)
                hold_store[name] = hp
            best = min(ORDER, key=lambda n: (round(res[n]["cv"]["rmse"], 6), ORDER.index(n)))
            # ---- intervals: (a) global residual quantiles ----
            resid = y_all - oof_store[best]
            q = {p: float(np.nanquantile(resid, p)) for p in (0.05, 0.25, 0.5, 0.75, 0.95)}
            hp = hold_store[best]; y_h = y_all[te_mask]
            cov_g = {"90": _cov(y_h, hp + q[0.05], hp + q[0.95]), "50": _cov(y_h, hp + q[0.25], hp + q[0.75]),
                     "width90": float(q[0.95] - q[0.05])}
            # ---- intervals: (b) conditional quantile bands fit on the OOF residuals of the training part ----
            band_metrics, band = None, None
            if best not in ("mean",):
                try:
                    qb = QuantileBand(feats).fit(X_all[tr_mask], resid[tr_mask])
                    qh = qb.predict(X_all[te_mask])
                    cov_c = {"90": _cov(y_h, hp + qh[0.05], hp + qh[0.95]), "50": _cov(y_h, hp + qh[0.25], hp + qh[0.75]),
                             "width90": float(np.mean(qh[0.95] - qh[0.05]))}
                    band_metrics = cov_c
                    band = QuantileBand(feats).fit(X_all, resid)      # final band on all OOF residuals
                except Exception as e:   # noqa
                    band_metrics = {"error": str(e)}
            use_conditional = bool(band is not None and band_metrics and "90" in band_metrics and
                                   abs(band_metrics["90"] - 0.90) <= abs(cov_g["90"] - 0.90) + 0.02 and
                                   band_metrics["width90"] <= cov_g["width90"] * 1.05)
            final = make(best, target, feats)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                final.fit(X_all, y_all)
            models[(target, k)] = {"model": final, "name": best, "features": feats, "resid_q": q,
                                   "band": band if use_conditional else None, "interval_kind": "conditional" if use_conditional else "global",
                                   "train_median": X_all.median().to_dict(),
                                   "coverage": band_metrics if use_conditional else cov_g,
                                   "cv": res[best]["cv"], "holdout": res[best]["holdout"],
                                   "directions": {f: DOC_DIRECTIONS[target].get(f, 0) for f in feats if DOC_DIRECTIONS[target].get(f, 0)}}
            metrics["per_phase"].setdefault(str(k), {})[target] = {
                "selected": best, "n_rows": int(len(rows)), "n_features": len(feats),
                "models": {n: {"cv": r["cv"], "holdout": r["holdout"]} for n, r in res.items()},
                "interval_resid_quantiles": q, "interval_kind": "conditional" if use_conditional else "global",
                "holdout_coverage": band_metrics if use_conditional else cov_g,
                "holdout_coverage_global": cov_g, "holdout_coverage_conditional": band_metrics,
                "target_sd": float(np.std(y_all)),
            }
            importance[f"{target}_phase{k}"] = _importance(final, feats, X_all, y_all)
            if verbose:
                cc = metrics["per_phase"][str(k)][target]["holdout_coverage"]
                print(f"phase {k:2d} {target}: best={best:16s} CV RMSE={res[best]['cv']['rmse']:.4f} MAE={res[best]['cv']['mae']:.4f} "
                      f"R2={res[best]['cv']['r2']:.3f} | mean RMSE={res['mean']['cv']['rmse']:.4f} physics RMSE={res['physics']['cv']['rmse']:.4f} "
                      f"mono RMSE={res['hybrid_hgb_mono']['cv']['rmse']:.4f} | holdout RMSE={res[best]['holdout']['rmse']:.4f} "
                      f"cov90={cc['90']:.2f} ({'cond' if use_conditional else 'global'})", flush=True)
    metrics["summary"] = {
        "n_batches": int(n_batches), "n_holdout_batches": int(n_hold), "n_rows": int(len(ft)), "data_label": data_label,
        "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"), "train_seconds": round(time.time() - t_start, 1),
        "validation": f"GroupKFold({n_splits}) by batch id + chronological hold-out of the last {n_hold} batches",
        "candidates": ORDER,
        "targets": {t: {"spec": CQA[t]["release_spec"], "sd_in_training_data": float(ft[ft['phase'] == 14][t].std())} for t in TARGETS},
        "batch_date_range": [str(batches["start_time"].min()), str(batches["start_time"].max())],
        "doc_directions": DOC_DIRECTIONS, "dropped_implausible_labels": int(n_dropped_label), "empty_features": empty_feats,
    }
    inherited = inherit_better_earlier(models, metrics)
    if verbose and inherited:
        print("phases that keep an earlier phase's model (it was more accurate): " + ", ".join(inherited), flush=True)
    metrics["summary"]["inherited_models"] = inherited
    joblib.dump({"models": models, "summary": metrics["summary"]}, out_dir / "cdc_models.joblib")
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, default=float))
    (out_dir / "feature_importance.json").write_text(json.dumps(importance, indent=1, default=float))
    return metrics


def inherit_better_earlier(models: dict, metrics: dict, min_gain: float = 0.0) -> list:
    """A phase-k model must never be worse than the best model of an earlier phase: everything an earlier model uses is
    already known at phase k. Where an earlier phase's kept model has a lower batch-grouped CV RMSE (same batches), phase k
    uses that model. Changes models / metrics in place and returns the list of 'target pk<-pj' replacements."""
    out = []
    for target in TARGETS:
        best = None                     # (cv rmse, phase) of the best model so far
        for k in range(1, 15):
            key = (target, k)
            if key not in models:
                continue
            cur = models[key]
            if cur.get("from_phase"):
                continue
            rmse = cur["cv"]["rmse"]
            if best is not None and best[0] < rmse - min_gain:
                j = best[1]; src = models[(target, j)]
                models[key] = {**src, "from_phase": j}
                r = metrics["per_phase"][str(k)][target]
                label = f"{src['name']} (phase {j} model)"
                r["models"][label] = {"cv": src["cv"], "holdout": src["holdout"]}
                r.update(selected=label, inherited_from_phase=j, interval_kind=src.get("interval_kind", "global"),
                         holdout_coverage=src["coverage"], n_features=len(src["features"]))
                out.append(f"{target} p{k}<-p{j}")
            elif best is None or rmse < best[0]:
                best = (rmse, k)
    return out


def _importance(model, feats, X, y):
    """Impurity importance for sklearn trees, |coef*sd| for ridge, permutation importance otherwise (HGB)."""
    base = model.base if isinstance(model, Hybrid) else model
    try:
        est = base[-1] if hasattr(base, "steps") else base
        if hasattr(est, "feature_importances_"):
            imp = est.feature_importances_
        elif hasattr(est, "coef_"):
            imp = np.abs(est.coef_) * np.nan_to_num(X.std().values, nan=0.0)
        else:
            Xf = X.fillna(X.median())
            r = permutation_importance(model, Xf, y, n_repeats=3, random_state=0, scoring="neg_mean_squared_error")
            imp = np.clip(r.importances_mean, 0, None)
        s = pd.Series(imp, index=feats).sort_values(ascending=False)
        s = s / s.sum() if s.sum() > 0 else s
        return [{"feature": f, "importance": float(v)} for f, v in s.head(15).items()]
    except Exception:   # noqa
        return []


# -----------------------------------------------------------------------------------------------
# prediction
# -----------------------------------------------------------------------------------------------
class PhaseModels:
    def __init__(self, path):
        d = joblib.load(path)
        self.models = d["models"]; self.summary = d["summary"]
        self.path = str(path)

    def available_phases(self, target="ph"):
        return sorted(k for (t, k) in self.models if t == target)

    def predict(self, features: dict, k: int, target: str, with_drivers: bool = True) -> dict:
        key = (target, k)
        if key not in self.models:
            return {"value": None, "lo": None, "hi": None, "model": None, "note": f"no trained model for phase {k}"}
        m = self.models[key]
        X = pd.DataFrame([{f: features.get(f, np.nan) for f in m["features"]}]).astype(float)
        missing = [f for f in m["features"] if X[f].isna().iloc[0]]
        X_f = X.fillna(pd.Series(m["train_median"]))
        val = float(m["model"].predict(X_f)[0])
        if m.get("band") is not None:
            qb = m["band"].predict(X_f)
            lo, l25, h75, hi = float(qb[0.05][0]), float(qb[0.25][0]), float(qb[0.75][0]), float(qb[0.95][0])
            kind = "90 % conditional quantile band (OOF residual model)"
        else:
            q = m["resid_q"]; lo, l25, h75, hi = q[0.05], q[0.25], q[0.75], q[0.95]
            kind = "90 % (OOF residual quantiles)"
        out = {"value": round(val, 4), "lo": round(val + lo, 4), "hi": round(val + hi, 4),
               "lo50": round(val + l25, 4), "hi50": round(val + h75, 4), "interval": kind, "interval_kind": m.get("interval_kind", "global"),
               "model": m["name"], "from_phase": m.get("from_phase"), "n_features": len(m["features"]), "missing_inputs": missing,
               "cv": m["cv"], "holdout": m["holdout"], "coverage": m["coverage"], "constrained": bool(m.get("directions"))}
        out["drivers"] = self.local_drivers(features, k, target, X_f, val) if with_drivers else []
        return out

    def local_drivers(self, features, k, target, X_f, val, top=8):
        """Local attribution: effect of resetting each input to its training median ('what-if' on the fitted model)."""
        m = self.models[(target, k)]
        est = m["model"]
        base = est.base if isinstance(est, Hybrid) else est
        inner = base[-1] if hasattr(base, "steps") else base
        if hasattr(inner, "feature_importances_"):
            order = list(pd.Series(inner.feature_importances_, index=m["features"]).sort_values(ascending=False).index[:top * 2])
        elif hasattr(inner, "coef_"):
            order = list(pd.Series(np.abs(inner.coef_), index=m["features"]).sort_values(ascending=False).index[:top * 2])
        else:
            order = list(m["features"])     # HGB: probe every input (cheap: one prediction each)
        drivers = []
        for f in order:
            if f in EXCLUDE_FEATURES:
                continue
            Xm = X_f.copy(); Xm[f] = m["train_median"].get(f, Xm[f].iloc[0])
            delta = val - float(est.predict(Xm)[0])
            if abs(delta) < 1e-6:
                continue
            drivers.append({"feature": f, "value": float(X_f[f].iloc[0]), "train_median": float(m["train_median"].get(f, np.nan)),
                            "effect": round(delta, 4), "description": next((d["description"] for d in FEATURE_DOC if d["feature"] == f), f),
                            "documented_direction": DOC_DIRECTIONS[target].get(f, 0)})
        drivers.sort(key=lambda d: -abs(d["effect"]))
        return drivers[:top]

"""Land cover classification using Random Forest on spectral + index features."""
from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np
import xarray as xr
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder

from ..config import settings
from ..processing.indices import compute_all
from ..processing.preprocess import flatten_for_sklearn, mask_clouds, normalize_bands

LAND_COVER_CLASSES = {
    0: "water",
    1: "urban",
    2: "bare_soil",
    3: "sparse_vegetation",
    4: "dense_vegetation",
    5: "cropland",
    6: "wetland",
}

# Approximate Sentinel-2 spectral signatures (reflectance 0-1) for synthetic training
SPECTRAL_SIGNATURES = {
    "water":             {"blue": 0.07, "green": 0.06, "red": 0.04, "nir": 0.02, "swir16": 0.01, "swir22": 0.01},
    "urban":             {"blue": 0.15, "green": 0.14, "red": 0.15, "nir": 0.16, "swir16": 0.18, "swir22": 0.15},
    "bare_soil":         {"blue": 0.12, "green": 0.14, "red": 0.18, "nir": 0.22, "swir16": 0.28, "swir22": 0.22},
    "sparse_vegetation": {"blue": 0.05, "green": 0.08, "red": 0.06, "nir": 0.25, "swir16": 0.15, "swir22": 0.09},
    "dense_vegetation":  {"blue": 0.03, "green": 0.07, "red": 0.04, "nir": 0.42, "swir16": 0.12, "swir22": 0.06},
    "cropland":          {"blue": 0.06, "green": 0.10, "red": 0.08, "nir": 0.35, "swir16": 0.20, "swir22": 0.12},
    "wetland":           {"blue": 0.05, "green": 0.07, "red": 0.05, "nir": 0.18, "swir16": 0.08, "swir22": 0.04},
}


def generate_synthetic_training_data(
    n_samples_per_class: int = 500,
    noise_std: float = 0.02,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Generate synthetic spectral training data from known signatures."""
    rng = np.random.default_rng(seed)
    bands = ["blue", "green", "red", "nir", "swir16", "swir22"]
    X, y = [], []

    for label, sig in SPECTRAL_SIGNATURES.items():
        means = np.array([sig[b] for b in bands])
        samples = rng.normal(means, noise_std, size=(n_samples_per_class, len(bands)))
        samples = np.clip(samples, 0, 1)
        # Add derived indices
        ndvi = (samples[:, 3] - samples[:, 2]) / (samples[:, 3] + samples[:, 2] + 1e-9)
        ndwi = (samples[:, 1] - samples[:, 3]) / (samples[:, 1] + samples[:, 3] + 1e-9)
        evi = 2.5 * (samples[:, 3] - samples[:, 2]) / (samples[:, 3] + 6 * samples[:, 2] - 7.5 * samples[:, 0] + 1 + 1e-9)
        features = np.hstack([samples, ndvi[:, None], ndwi[:, None], evi[:, None]])
        X.append(features)
        y.extend([label] * n_samples_per_class)

    return np.vstack(X), np.array(y), bands + ["ndvi", "ndwi", "evi"]


class LandCoverClassifier:
    def __init__(self, n_estimators: int = 200, model_path: Path | None = None):
        self.model_path = model_path or (Path(settings.models_dir) / "land_cover_rf.pkl")
        self.clf = RandomForestClassifier(
            n_estimators=n_estimators,
            max_depth=20,
            min_samples_split=5,
            n_jobs=-1,
            random_state=42,
            class_weight="balanced",
        )
        self.le = LabelEncoder()
        self.feature_names: list[str] = []
        self.trained = False

    def train(self, X: np.ndarray, y: np.ndarray, feature_names: list[str]) -> dict:
        self.feature_names = feature_names
        y_enc = self.le.fit_transform(y)
        X_tr, X_te, y_tr, y_te = train_test_split(X, y_enc, test_size=0.2, random_state=42, stratify=y_enc)
        self.clf.fit(X_tr, y_tr)
        self.trained = True
        y_pred = self.clf.predict(X_te)
        report = classification_report(y_te, y_pred, target_names=self.le.classes_, output_dict=True)
        return report

    def train_on_synthetic(self, **kwargs) -> dict:
        X, y, feat_names = generate_synthetic_training_data(**kwargs)
        return self.train(X, y, feat_names)

    def predict_scene(self, ds: xr.Dataset) -> tuple[np.ndarray, np.ndarray]:
        """Predict land cover for every pixel in a scene. Returns (label_map, prob_map)."""
        if not self.trained:
            raise RuntimeError("Model not trained. Call train() or load().")
        bands = ["blue", "green", "red", "nir", "swir16", "swir22"]
        available = [b for b in bands if b in ds.data_vars]
        flat, valid, (h, w) = flatten_for_sklearn(ds, available)

        indices = _compute_index_features(flat, available)
        features = np.hstack([flat, indices])
        # Align feature count
        if features.shape[1] < len(self.feature_names):
            pad = np.zeros((features.shape[0], len(self.feature_names) - features.shape[1]))
            features = np.hstack([features, pad])

        preds = np.full(h * w, -1, dtype=int)
        probs = np.zeros(h * w)
        preds[valid] = self.clf.predict(features[valid])
        probs[valid] = self.clf.predict_proba(features[valid]).max(axis=1)

        label_map = preds.reshape(h, w)
        prob_map = probs.reshape(h, w)
        return label_map, prob_map

    def class_names(self) -> list[str]:
        return list(self.le.classes_)

    def save(self):
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.model_path, "wb") as f:
            pickle.dump({"clf": self.clf, "le": self.le, "features": self.feature_names}, f)

    def load(self):
        # pickle.load executes arbitrary code on malicious files. Only load
        # models from the trusted models_dir, never an attacker-supplied path.
        path = Path(self.model_path).resolve()
        models_dir = settings.models_dir.resolve()
        if models_dir not in path.parents:
            raise ValueError(
                f"Refusing to load model outside trusted models_dir: {path}"
            )
        with open(path, "rb") as f:
            state = pickle.load(f)
        self.clf = state["clf"]
        self.le = state["le"]
        self.feature_names = state["features"]
        self.trained = True


def _compute_index_features(X: np.ndarray, band_names: list[str]) -> np.ndarray:
    bi = {b: i for i, b in enumerate(band_names)}
    indices = []
    if "nir" in bi and "red" in bi:
        ndvi = (X[:, bi["nir"]] - X[:, bi["red"]]) / (X[:, bi["nir"]] + X[:, bi["red"]] + 1e-9)
        indices.append(ndvi[:, None])
    if "green" in bi and "nir" in bi:
        ndwi = (X[:, bi["green"]] - X[:, bi["nir"]]) / (X[:, bi["green"]] + X[:, bi["nir"]] + 1e-9)
        indices.append(ndwi[:, None])
    if "nir" in bi and "red" in bi and "blue" in bi:
        evi = 2.5 * (X[:, bi["nir"]] - X[:, bi["red"]]) / (
            X[:, bi["nir"]] + 6 * X[:, bi["red"]] - 7.5 * X[:, bi["blue"]] + 1 + 1e-9
        )
        indices.append(evi[:, None])
    return np.hstack(indices) if indices else np.empty((len(X), 0))

"""Tests for land cover classifier."""
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecosentinel.ml.classifier import LandCoverClassifier, generate_synthetic_training_data


def test_synthetic_data_shape():
    X, y, feat_names = generate_synthetic_training_data(n_samples_per_class=50)
    assert X.shape[0] == 50 * 7  # 7 classes
    assert X.shape[1] == len(feat_names)
    assert len(y) == X.shape[0]


def test_synthetic_data_bounded():
    X, y, _ = generate_synthetic_training_data(n_samples_per_class=100)
    band_cols = X[:, :6]
    assert np.all(band_cols >= 0)
    assert np.all(band_cols <= 1)


def test_classifier_train_and_predict():
    clf = LandCoverClassifier(n_estimators=20)
    report = clf.train_on_synthetic(n_samples_per_class=100)
    assert clf.trained
    assert report["accuracy"] > 0.80


def test_classifier_class_names():
    clf = LandCoverClassifier(n_estimators=10)
    clf.train_on_synthetic(n_samples_per_class=50)
    names = clf.class_names()
    assert "dense_vegetation" in names
    assert "water" in names


def test_classifier_save_load(tmp_path):
    model_path = tmp_path / "test_model.pkl"
    clf = LandCoverClassifier(n_estimators=10, model_path=model_path)
    clf.train_on_synthetic(n_samples_per_class=50)
    clf.save()
    assert model_path.exists()

    clf2 = LandCoverClassifier(model_path=model_path)
    clf2.load()
    assert clf2.trained
    assert clf2.class_names() == clf.class_names()

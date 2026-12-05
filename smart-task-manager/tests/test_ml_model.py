"""ML model (models/risk_model.joblib + risk_model_meta.json): robust predictions and reproducible test metrics.

The metric check needs the training data: set STM_DATASET=/path/to/student_performance_dataset.csv (or put the
file in ../FYP_ML_Model/data/). Without it, that one test is skipped.
"""
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from core.risk import load_model, predict_student_risk

MODEL, META = load_model()
LEVELS = {"High", "Medium", "Low"}


def check(result):
    assert result["risk_level"] in LEVELS
    probs = result["probabilities"]
    assert set(probs) == LEVELS and all(0 <= p <= 1 for p in probs.values())
    assert sum(probs.values()) == pytest.approx(1.0, abs=1e-6)
    assert result["risk_level"] == max(probs, key=probs.get)


def typical():
    a = dict(META["feature_medians"])
    a["mental_state"] = "Balanced"
    return a


def test_meta_matches_model():
    assert META["model_type"] == "LogisticRegression" and len(META["features"]) == 15
    assert META["class_order_performance"] == ["Low", "Medium", "High"]
    assert META["performance_to_risk"] == {"Low": "High", "Medium": "Medium", "High": "Low"}


def test_typical_student():
    check(predict_student_risk(typical()))


def test_extreme_students_go_the_right_way():
    lo = META["feature_ranges"]
    good, bad = typical(), typical()
    for f, (mn, mx) in lo.items():
        coef = META["risk_coefficients"].get(f, 0)
        good[f] = mn if coef > 0 else mx                   # every answer on the low-risk side
        bad[f] = mx if coef > 0 else mn
    good["mental_state"], bad["mental_state"] = "Focused", "Burnout"
    g, b = predict_student_risk(good), predict_student_risk(bad)
    check(g), check(b)
    assert g["risk_level"] == "Low" and b["risk_level"] == "High"


@pytest.mark.parametrize("change", [
    {"study_hours_per_day": 99}, {"study_hours_per_day": -5}, {"attendance_percentage": 1000},
    {"sleep_hours": 0}, {"mental_state": "Unknown mood"}, {"focus_score": None}, {"mental_state": None}])
def test_out_of_range_and_missing_values_never_crash(change):
    check(predict_student_risk({**typical(), **change}))


def test_empty_answers_never_crash():
    check(predict_student_risk({}))
    check(predict_student_risk({"study_hours_per_day": 3}))


def _dataset():
    for p in (os.environ.get("STM_DATASET"),
              Path(__file__).resolve().parents[2] / "FYP_ML_Model" / "data" / "student_performance_dataset.csv"):
        if p and Path(p).exists():
            return Path(p)
    return None


@pytest.mark.skipif(_dataset() is None, reason="training dataset not available (set STM_DATASET)")
def test_reported_metrics_reproduce_on_the_saved_split():
    """Same split as the notebook (test_size=0.2, stratified, random_state=42); score the saved model."""
    from sklearn.metrics import accuracy_score, f1_score, recall_score
    from sklearn.model_selection import train_test_split
    df = pd.read_csv(_dataset())
    X = df.drop(columns=["student_id", "final_exam_score", "performance_category"])
    order = ["Low", "Medium", "High"]
    y = df["performance_category"].map({c: i for i, c in enumerate(order)}).astype(int)
    _, X_test, _, y_test = train_test_split(X, y, test_size=0.2, stratify=y, random_state=42)
    pred = MODEL.predict(X_test[META["features"]])
    acc = accuracy_score(y_test, pred)
    f1 = f1_score(y_test, pred, average="macro")
    rec_high_risk = recall_score(y_test, pred, average=None)[0]          # Low performance = HIGH risk
    print(f"\nreproduced: accuracy={acc:.4f} macro-F1={f1:.4f} high-risk recall={rec_high_risk:.4f} "
          f"(n_test={len(y_test)})")
    m = META["test_metrics"]
    assert acc == pytest.approx(m["Accuracy"], abs=0.001)
    assert f1 == pytest.approx(m["F1 (macro)"], abs=0.001)
    assert rec_high_risk == pytest.approx(m["Recall: HIGH-risk class"], abs=0.001)
    assert np.isin(pred, [0, 1, 2]).all()

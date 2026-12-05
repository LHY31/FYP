"""Deadline-risk prediction.

1) Student-level risk  = trained Logistic Regression model (notebook Part 6) on the onboarding answers.
2) Task-level risk     = student risk combined with task factors (workload vs time left, progress).
"""
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from core import clock

MODEL_DIR = Path(__file__).resolve().parent.parent / "models"

# Friendly wording for the onboarding questionnaire and explanations
QUESTIONS = {
    "mental_state": ("Which best describes how you have felt about your studies recently?", None),
    "procrastination_index": ("How often do you put off starting your work? (1 = never, 10 = always)", None),
    "study_hours_per_day": ("On a normal day, how many hours do you study?", "hours"),
    "consistency_score": ("How consistent is your study routine from week to week? (1 = very irregular, 10 = very consistent)", None),
    "focus_score": ("How well can you focus when you study? (1 = very poorly, 10 = very well)", None),
    "motivation_level": ("How motivated do you feel about your studies? (1 = not at all, 10 = very)", None),
    "revision_efficiency": ("How effective are your revision sessions? (1 = not effective, 10 = very effective)", None),
    "burnout_risk": ("How close to burnout do you feel? (1 = not at all, 10 = completely exhausted)", None),
    "stress_level": ("How stressed are you about your studies? (1 = not stressed, 10 = extremely stressed)", None),
    "social_media_hours": ("How many hours a day do you spend on social media?", "hours"),
    "assignment_completion_rate": ("Roughly what percentage of your assignments do you complete fully?", "%"),
    "attendance_percentage": ("What is your approximate class attendance?", "%"),
    "financial_stress": ("How much does money worry affect you? (1 = not at all, 10 = a lot)", None),
    "deep_work_sessions": ("How many distraction-free study sessions do you have per week?", "sessions"),
    "sleep_hours": ("How many hours do you sleep per night?", "hours"),
}

LABELS = {
    "mental_state": "your current mental state", "procrastination_index": "procrastination",
    "study_hours_per_day": "daily study hours", "consistency_score": "study consistency",
    "focus_score": "focus", "motivation_level": "motivation", "revision_efficiency": "revision effectiveness",
    "burnout_risk": "burnout", "stress_level": "stress", "social_media_hours": "social media time",
    "assignment_completion_rate": "assignment completion", "attendance_percentage": "attendance",
    "financial_stress": "financial stress", "deep_work_sessions": "deep-work sessions", "sleep_hours": "sleep",
}

RISK_SCORE = {"High": 1.0, "Medium": 0.5, "Low": 0.0}


@lru_cache(maxsize=1)
def load_model():
    model = joblib.load(MODEL_DIR / "risk_model.joblib")
    meta = json.loads((MODEL_DIR / "risk_model_meta.json").read_text())
    return model, meta


def _row(answers: dict, meta: dict) -> pd.DataFrame:
    """One model input row. Missing or empty answers become NaN, which the model's imputers fill with the
    training median / most common value (so an old or partial profile never crashes)."""
    clean = {f: (None if answers.get(f) in ("", None) else answers.get(f)) for f in meta["features"]}
    row = pd.DataFrame([clean], columns=meta["features"])
    num = meta["numeric_features"]
    row[num] = row[num].apply(pd.to_numeric, errors="coerce")
    return row


def predict_student_risk(answers: dict) -> dict:
    """answers -> {'risk_level', 'probabilities', 'factors'}"""
    model, meta = load_model()
    row = _row(answers, meta)
    proba = model.predict_proba(row)[0]
    perf_classes = meta["class_order_performance"]               # ['Low', 'Medium', 'High'] performance
    to_risk = meta["performance_to_risk"]
    probs = {to_risk[c]: float(p) for c, p in zip(perf_classes, proba)}
    level = max(probs, key=probs.get)
    return {"risk_level": level, "probabilities": probs, "factors": explain(answers)}


def explain(answers: dict, top_n: int = 3) -> dict:
    """Which answers push this student's risk up or down most (coefficient x standardised value)."""
    model, meta = load_model()
    prep = model.named_steps["prep"]
    lr = model.named_steps["model"]
    row = _row(answers, meta)
    x = prep.transform(row)
    x = x.toarray()[0] if hasattr(x, "toarray") else np.asarray(x)[0]
    names = [n.split("__", 1)[1] for n in prep.get_feature_names_out()]
    contrib = {}
    for n, v, c in zip(names, x, lr.coef_[0]):         # coef_[0] = Low-performance = HIGH-risk class
        key = "mental_state" if n.startswith("mental_state_") else n
        contrib[key] = contrib.get(key, 0) + float(v * c)
    s = pd.Series(contrib).sort_values()
    medians = meta["feature_medians"]

    def describe(k):
        v = answers.get(k)
        if k == "mental_state":
            return f"feeling '{v}'" if v else "mental state not answered"
        try:
            return f"{'high' if float(v) >= medians.get(k, 0) else 'low'} {LABELS.get(k, k)}"
        except (TypeError, ValueError):
            return f"{LABELS.get(k, k)} (not answered)"

    raise_risk = [(describe(k), round(v, 2)) for k, v in s[::-1].items() if v > 0.05][:top_n]
    lower_risk = [(describe(k), round(v, 2)) for k, v in s.items() if v < -0.05][:top_n]
    return {"raise": raise_risk, "lower": lower_risk}


def task_risk(student_probs: dict | None, subtasks: list[dict], deadline: date, daily_hours: float,
              today: date | None = None) -> dict:
    """Combine the ML student risk with task factors -> score 0..1 and level."""
    today = today or clock.today()
    days_left = (deadline - today).days
    todo = [s for s in subtasks if s["status"] != "done"]
    total_h = sum(s["est_hours"] for s in subtasks) or 1
    remaining_h = sum(s["est_hours"] for s in todo)
    progress = 1 - remaining_h / total_h

    if not todo:
        return {"score": 0.0, "level": "Done", "days_left": days_left, "remaining_h": 0,
                "progress": 1.0, "urgency": 0.0, "behind": 0, "student": 0.0, "parts": {}}

    student = (student_probs or {}).get("High", 0.33) * 1.0 + (student_probs or {}).get("Medium", 0.33) * 0.5
    available_h = max(days_left, 0) * max(daily_hours, 0.5)
    urgency = min(remaining_h / available_h, 1.0) if available_h > 0 else 1.0
    behind = sum(1 for s in todo if date.fromisoformat(s["planned_due"]) < today)
    behind_ratio = behind / len(subtasks)

    # The ML study-habit prediction is the biggest single factor (core of the system); the task's own
    # time pressure and progress adjust it.
    behind_part = min(behind_ratio * 2, 1.0)
    parts = {"student": 0.40 * student, "urgency": 0.35 * urgency, "behind": 0.25 * behind_part}
    score = sum(parts.values())
    if days_left < 0:
        score = 1.0
    level = "High" if score >= 0.6 else "Medium" if score >= 0.35 else "Low"
    return {"score": round(score, 3), "level": level, "days_left": days_left, "remaining_h": remaining_h,
            "parts": {k: round(v, 3) for k, v in parts.items()},
            "progress": progress, "urgency": urgency, "behind": behind, "student": student}


def priority(risk: dict) -> float:
    """Higher = do first. Mix of risk and how close the deadline is."""
    if risk["level"] == "Done":
        return -1
    closeness = 1 / (1 + max(risk["days_left"], 0) / 7)     # 1.0 when due today, 0.5 when due in a week
    return round(0.6 * risk["score"] + 0.4 * closeness, 3)

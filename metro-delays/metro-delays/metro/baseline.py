"""The score any machine learning model has to beat.

Predicts the chance of a 5+ minute extra wait as the past rate for that line, station,
hour and weekday/weekend. It is tested on the most recent days only, never on
days it learned from. Scores are Brier scores: 0 is perfect, lower is better.
"""
from collections import defaultdict

MIN_DAYS = 7
SMOOTHING = 20   # with few examples, lean toward the overall rate


def key(e):
    return e["route"], e["station"], e["hour"], e["weekend"]


def fit(train):
    overall = sum(e["late"] for e in train) / len(train)
    counts = defaultdict(lambda: [0, 0])
    for e in train:
        counts[key(e)][0] += e["late"]
        counts[key(e)][1] += 1

    def predict(e):
        late, n = counts.get(key(e), (0, 0))
        return (late + SMOOTHING * overall) / (n + SMOOTHING)
    return predict, overall


def brier(predictions, test):
    return sum((p - e["late"]) ** 2 for p, e in zip(predictions, test)) / len(test)


def evaluate(examples, min_days=MIN_DAYS):
    days = sorted({e["service_date"] for e in examples})
    if len(days) < min_days:
        return {"ready": False, "days": len(days), "needed": min_days}
    cutoff = days[-max(1, len(days) // 5)]
    train = [e for e in examples if e["service_date"] < cutoff]
    test = [e for e in examples if e["service_date"] >= cutoff]
    predict, overall = fit(train)
    return {
        "ready": True, "days": len(days), "test_from": cutoff,
        "train": len(train), "test": len(test),
        "late_rate_test": sum(e["late"] for e in test) / len(test),
        "brier_overall_rate": brier([overall] * len(test), test),
        "brier_baseline": brier([predict(e) for e in test], test),
    }

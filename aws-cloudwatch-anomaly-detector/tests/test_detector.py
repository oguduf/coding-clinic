from datetime import datetime, timedelta, timezone
import pytest
from detector import analyze

END = datetime(2026, 1, 1, 2, 0, tzinfo=timezone.utc)
SETTINGS = {"period_seconds": 300, "lookback_minutes": 120, "minimum_baseline_points": 2, "warning_zscore": 3.0, "critical_zscore": 4.0}

def points(values):
    return [{"timestamp": (END - timedelta(minutes=5*(len(values)-i))).isoformat(), "value": v} for i, v in enumerate(values)]

@pytest.mark.parametrize("current,expected", [(2,"NORMAL"),(3,"WARNING"),(4,"CRITICAL")])
def test_thresholds(current, expected):
    result = analyze(points([-1, 1, current]), SETTINGS, "high", END)
    assert result["status"] == expected
    assert result["historical_mean"] == 0 and result["standard_deviation"] == 1

@pytest.mark.parametrize("direction,value,status", [("high",-5,"NORMAL"),("low",-5,"CRITICAL"),("both",-3,"WARNING")])
def test_direction(direction, value, status):
    assert analyze(points([-1, 1, value]), SETTINGS, direction, END)["status"] == status

def test_zero_deviation_and_insufficient():
    assert analyze(points([1, 1, 2]), SETTINGS, "high", END)["status"] == "CONSTANT_BASELINE_DEVIATION"
    assert analyze(points([1, 2]), SETTINGS, "high", END)["status"] == "INSUFFICIENT_DATA"

def test_invalid_and_stale():
    assert analyze(points([1, 2, float("nan")]), SETTINGS, "high", END)["status"] == "INVALID_DATA"
    assert analyze(points([1, 2, 3]), SETTINGS, "high", END + timedelta(hours=1))["status"] == "STALE_DATA"

def test_unsorted_and_duplicate_timestamps():
    original = points([-1, 1, 4])
    assert analyze(list(reversed(original)) + [original[-1]], SETTINGS, "high", END)["status"] == "CRITICAL"

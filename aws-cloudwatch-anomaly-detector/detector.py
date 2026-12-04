"""Analyze one metric series against its earlier measurements."""
from datetime import datetime, timedelta, timezone
import math
import statistics


def parse_time(value):
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError("timestamp must be ISO-8601")
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return dt.astimezone(timezone.utc)


def analyze(measurements, settings, direction, reference_time):
    """No point at or after the latest completed period end is used."""
    try:
        reference = parse_time(reference_time)
        period = settings["period_seconds"]
        end = datetime.fromtimestamp(int(reference.timestamp()) // period * period, timezone.utc)
        start = end - timedelta(minutes=settings["lookback_minutes"])
        unique = {}
        for item in measurements:
            timestamp = parse_time(item["timestamp"])
            value = item["value"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("invalid numeric measurement")
            if start <= timestamp < end:
                # A timestamp is the start of its CloudWatch aggregation period.
                unique[timestamp] = float(value)
        points = sorted(unique.items())
        if not points:
            return {"status": "INSUFFICIENT_DATA", "reason": "no completed measurements"}
        if end - points[-1][0] > timedelta(seconds=period * 2):
            return {"status": "STALE_DATA", "reason": "latest completed measurement is stale"}
        baseline = [v for _, v in points[:-1]]
        if len(baseline) < settings["minimum_baseline_points"]:
            return {"status": "INSUFFICIENT_DATA", "reason": "too few baseline points"}
        timestamp, current = points[-1]
        mean = statistics.mean(baseline)
        deviation = statistics.pstdev(baseline)
        result = {"timestamp": timestamp.isoformat().replace("+00:00", "Z"), "current_value": current,
                  "historical_mean": mean, "standard_deviation": deviation, "baseline_points": len(baseline)}
        if deviation == 0:
            difference = current - mean
            matches = (direction == "high" and difference > 0) or (direction == "low" and difference < 0) or (direction == "both" and difference != 0)
            result.update(status="CONSTANT_BASELINE_DEVIATION" if matches else "NORMAL", zscore=None)
            return result
        z = (current - mean) / deviation
        score = z if direction == "high" else -z if direction == "low" else abs(z)
        status = "CRITICAL" if score >= settings["critical_zscore"] else "WARNING" if score >= settings["warning_zscore"] else "NORMAL"
        result.update(status=status, zscore=z)
        return result
    except (ValueError, TypeError, KeyError, OverflowError, statistics.StatisticsError):
        return {"status": "INVALID_DATA", "reason": "invalid metric values or timestamps"}

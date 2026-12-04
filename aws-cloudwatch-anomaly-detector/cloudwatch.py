"""Collect completed CloudWatch periods only; clients are injected for tests."""
from datetime import datetime, timedelta, timezone
from detector import parse_time


class CollectionError(RuntimeError):
    pass


def query(metric, period):
    return {"Id": "metric1", "MetricStat": {"Metric": {"Namespace": metric["namespace"], "MetricName": metric["metric_name"], "Dimensions": [{"Name": name, "Value": value} for name, value in sorted(metric["dimensions"].items())]}, "Period": period, "Stat": metric["statistic"], "Unit": metric["unit"]}, "ReturnData": True}


def collect(metric, settings, client, now):
    period = settings["period_seconds"]
    now = parse_time(now)
    end = datetime.fromtimestamp(int(now.timestamp()) // period * period, timezone.utc)
    args = {"StartTime": end - timedelta(minutes=settings["lookback_minutes"]), "EndTime": end, "MetricDataQueries": [query(metric, period)], "ScanBy": "TimestampAscending"}
    points = {}
    token = None
    seen = set()
    try:
        while True:
            request = dict(args)
            if token: request["NextToken"] = token
            response = client.get_metric_data(**request)
            for item in response.get("MetricDataResults", []):
                if item.get("Id") != "metric1":
                    raise CollectionError("unexpected CloudWatch metric identity")
                status = item.get("StatusCode")
                if status not in ("Complete", "PartialData"):
                    raise CollectionError("CloudWatch returned incomplete or forbidden data")
                times, values = item.get("Timestamps", []), item.get("Values", [])
                if len(times) != len(values): raise CollectionError("CloudWatch returned mismatched metric data")
                if status == "PartialData" and not response.get("NextToken"):
                    raise CollectionError("CloudWatch returned incomplete metric data")
                for timestamp, value in zip(times, values):
                    timestamp = parse_time(timestamp)
                    if args["StartTime"] <= timestamp < end: points[timestamp] = value
            token = response.get("NextToken")
            if not token: break
            if token in seen: raise CollectionError("CloudWatch pagination repeated a token")
            seen.add(token)
    except CollectionError:
        raise
    except Exception as exc:
        raise CollectionError("CloudWatch metric collection failed") from exc
    return [{"timestamp": key.isoformat().replace("+00:00", "Z"), "value": points[key]} for key in sorted(points)]

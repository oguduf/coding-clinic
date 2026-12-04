"""Offline-first CloudWatch anomaly analysis CLI."""
import argparse
from datetime import datetime, timezone
import json
import math
import sys
from pathlib import Path

from cloudwatch import CollectionError, collect
from detector import analyze, parse_time
from slack_notifier import NotificationError, notify, payload

ROOT = Path(__file__).resolve().parent


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def validate_settings(config):
    if not isinstance(config, dict): raise ValueError("settings must be an object")
    for key in ("period_seconds", "lookback_minutes", "minimum_baseline_points"):
        value = config.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0: raise ValueError(f"{key} must be a positive integer")
    if config["period_seconds"] % 60: raise ValueError("period_seconds must be a multiple of 60")
    if config["lookback_minutes"] * 60 < (config["minimum_baseline_points"] + 1) * config["period_seconds"]:
        raise ValueError("lookback must fit the baseline and current point")
    for key in ("warning_zscore", "critical_zscore"):
        n = config.get(key)
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) or n <= 0: raise ValueError(f"{key} must be a finite positive number")
    if config["critical_zscore"] <= config["warning_zscore"]: raise ValueError("critical_zscore must exceed warning_zscore")
    if not isinstance(config.get("region"), str) or not config["region"].strip(): raise ValueError("region is required")
    metrics = config.get("metrics")
    if not isinstance(metrics, list) or not metrics: raise ValueError("metrics must be a nonempty list")
    identities = set()
    for metric in metrics:
        if not isinstance(metric, dict): raise ValueError("each metric must be an object")
        for key in ("namespace", "metric_name", "statistic", "unit"):
            if not isinstance(metric.get(key), str) or not metric[key].strip(): raise ValueError(f"metric {key} is required")
        if metric["statistic"] not in {"Average", "Sum", "Minimum", "Maximum", "SampleCount"}: raise ValueError("unsupported statistic")
        if metric.get("direction") not in {"high", "low", "both"}: raise ValueError("unsupported direction")
        dims = metric.get("dimensions")
        if not isinstance(dims, dict) or not dims or any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in dims.items()): raise ValueError("nonempty string dimensions required")
        actions = metric.get("recommended_actions")
        if not isinstance(actions, list) or not actions or any(not isinstance(a, str) or not a.strip() for a in actions): raise ValueError("recommended_actions required")
        key = identity(metric)
        if key in identities: raise ValueError("duplicate metric configuration")
        identities.add(key)
    return config


def identity(metric):
    return (metric["namespace"], metric["metric_name"], tuple(sorted(metric["dimensions"].items())))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Analyze CloudWatch metrics without side effects by default")
    parser.add_argument("--config", default=str(ROOT / "config/settings.json"))
    parser.add_argument("--input", help="offline metric fixture")
    parser.add_argument("--output", help="analysis report JSON")
    parser.add_argument("--live", action="store_true", help="read live CloudWatch metrics")
    parser.add_argument("--send-alerts", action="store_true", help="send Slack alerts; requires --live")
    return parser.parse_args(argv)


def run(args, client_factory=None, notifier=notify):
    if args.live and args.input: raise ValueError("--input and --live cannot be combined")
    if args.send_alerts and not args.live: raise ValueError("--send-alerts requires --live")
    config = validate_settings(load_json(args.config))
    if args.live:
        if client_factory is None:
            import boto3
            def client_factory(region):
                return boto3.client("cloudwatch", region_name=region)
        try:
            client = client_factory(config["region"])
        except Exception as exc:
            raise CollectionError("Unable to initialize CloudWatch client") from exc
        reference = datetime.now(timezone.utc)
        fixture_series = None
    else:
        fixture = load_json(args.input or ROOT / "examples/anomalous-metrics.json")
        reference = parse_time(fixture["reference_time"])
        fixture_series = {}
        for series in fixture["series"]:
            key = identity(series)
            if key in fixture_series: raise ValueError("duplicate fixture metric series")
            fixture_series[key] = series
        if set(fixture_series) != {identity(metric) for metric in config["metrics"]}: raise ValueError("fixture series do not match configured metrics")
    results = []
    had_failure = False
    for metric in config["metrics"]:
        if args.live:
            measurements = collect(metric, config, client, reference)
        else:
            fixture_metric = fixture_series[identity(metric)]
            if fixture_metric.get("unit") != metric["unit"]: raise ValueError("fixture unit does not match configuration")
            measurements = fixture_metric["measurements"]
        result = analyze(measurements, config, metric["direction"], reference)
        result.update(metric=metric["metric_name"], namespace=metric["namespace"], dimensions=metric["dimensions"], resource=", ".join(f"{k}={v}" for k, v in sorted(metric["dimensions"].items())), region=config["region"], unit=metric["unit"], recommended_actions=metric["recommended_actions"])
        if result["status"] in {"WARNING", "CRITICAL"}:
            result["slack_payload"] = payload(result)
            try:
                result["notification_status"] = notifier(result["slack_payload"], send=args.send_alerts)
            except NotificationError as exc:
                result["notification_status"] = "failed"
                result["notification_error"] = str(exc)
                had_failure = True
        else:
            result["notification_status"] = "not_sent"
        results.append(result)
    report = {"mode": "live" if args.live else "dry-run", "reference_time": parse_time(reference).isoformat().replace("+00:00", "Z"), "results": results}
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 1 if had_failure else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run(parse_args()))
    except (ValueError, KeyError, TypeError, OSError, CollectionError, NotificationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)

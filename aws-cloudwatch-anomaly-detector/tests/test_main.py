import json
from pathlib import Path
import pytest
import main

ROOT = Path(__file__).resolve().parents[1]

def test_offline_fixture_report(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "collect", lambda *args: pytest.fail("AWS called"))
    report = tmp_path / "report.json"
    args = main.parse_args(["--input", str(ROOT / "examples/anomalous-metrics.json"), "--output", str(report)])
    assert main.run(args) == 0
    data=json.loads(report.read_text())
    assert data["mode"] == "dry-run" and data["results"][0]["status"] == "CRITICAL"
    assert data["results"][0]["notification_status"] == "dry-run"

def test_normal_fixture(tmp_path):
    report = tmp_path / "report.json"
    assert main.run(main.parse_args(["--input", str(ROOT / "examples/normal-metrics.json"), "--output", str(report)])) == 0
    assert all(r["status"] == "NORMAL" for r in json.loads(report.read_text())["results"])

def test_invalid_settings():
    config=main.load_json(ROOT / "config/settings.json"); config["critical_zscore"] = 2
    with pytest.raises(ValueError): main.validate_settings(config)

def test_reject_synthetic_sending_and_live_input():
    with pytest.raises(ValueError,match="requires --live"): main.run(main.parse_args(["--send-alerts"]))
    with pytest.raises(ValueError,match="cannot be combined"): main.run(main.parse_args(["--live", "--input", "fixture.json"]))


def test_live_delivery_failure_is_reported_without_real_services(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone
    from slack_notifier import NotificationError
    now = datetime.now(timezone.utc)
    end = datetime.fromtimestamp(int(now.timestamp()) // 300 * 300, timezone.utc)
    values = [29, 31, 28, 32, 30, 31, 29, 32, 28, 30, 31, 29, 90]
    points = [{"timestamp": (end - timedelta(minutes=5 * (len(values) - i))).isoformat(), "value": value} for i, value in enumerate(values)]
    monkeypatch.setattr(main, "collect", lambda *args: points)
    def fail(_message, send=False):
        assert send is True
        raise NotificationError("delivery failed")
    output = tmp_path / "failed.json"
    result = main.run(main.parse_args(["--live", "--send-alerts", "--output", str(output)]), client_factory=lambda _region: object(), notifier=fail)
    assert result == 1
    assert all(item["notification_status"] == "failed" for item in json.loads(output.read_text())["results"])

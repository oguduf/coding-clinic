import pytest
import requests
from slack_notifier import payload, notify, NotificationError

RESULT={"status":"CRITICAL","region":"us-east-1","resource":"example","metric":"CPUUtilization","current_value":90,"unit":"Percent","historical_mean":30,"standard_deviation":5,"zscore":12,"timestamp":"2026-01-01T01:55:00Z","recommended_actions":["Review processes"]}

def test_payload_and_dry_run():
    msg=payload(RESULT)
    assert "CRITICAL" in msg["text"] and "Review processes" in str(msg["blocks"])
    assert notify(msg, post=lambda *a, **k: pytest.fail("HTTP must not run")) == "dry-run"

def test_success():
    class Response: status_code=200; text="ok"
    assert notify({}, True, "https://hooks.slack.com/services/example", lambda *a, **k: Response()) == "sent"

def test_missing_url(monkeypatch):
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    with pytest.raises(NotificationError): notify({}, True)

def test_failure_does_not_expose_url():
    def fail(*args, **kwargs): raise requests.Timeout("secret-url")
    with pytest.raises(NotificationError) as exc: notify({}, True, "https://hooks.slack.com/services/example", fail)
    assert "secret-url" not in str(exc.value)

def test_non_success_status():
    class Response: status_code=429; text="rate_limited"
    with pytest.raises(NotificationError,match="429"): notify({}, True, "https://hooks.slack.com/services/example", lambda *a,**k: Response())

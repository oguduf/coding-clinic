"""Build Slack payloads and perform explicit, bounded webhook writes."""
import os
from urllib.parse import urlparse
import requests


class NotificationError(RuntimeError):
    pass


def payload(result):
    severity = result["status"]
    fields = [("Severity", severity), ("Region", result["region"]), ("Resource", result["resource"]),
              ("Metric", result["metric"]), ("Current", f'{result["current_value"]} {result["unit"]}'),
              ("Historical mean", result["historical_mean"]), ("Standard deviation", result["standard_deviation"]),
              ("Z-score", result["zscore"] if result["zscore"] is not None else "undefined"), ("Timestamp", result["timestamp"])]
    text = f'{severity}: {result["metric"]} on {result["resource"]}'
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": "CloudWatch metric anomaly"}},
              {"type": "section", "fields": [{"type": "mrkdwn", "text": f"*{name}*\n{value}"} for name, value in fields]},
              {"type": "section", "text": {"type": "plain_text", "text": "Recommended actions:\n" + "\n".join("- " + action for action in result["recommended_actions"])}}]
    return {"text": text, "blocks": blocks}


def notify(message, send=False, webhook_url=None, post=None):
    if not send: return "dry-run"
    url = webhook_url or os.getenv("SLACK_WEBHOOK_URL", "")
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"hooks.slack.com", "hooks.slack-gov.com"} or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise NotificationError("A valid HTTPS Slack webhook is required")
    sender = post or requests.post
    try:
        response = sender(url, json=message, timeout=10, allow_redirects=False)
        if response.status_code != 200 or response.text.strip() != "ok":
            raise NotificationError(f"Slack notification failed (HTTP {response.status_code})")
    except requests.RequestException as exc:
        raise NotificationError("Slack notification failed or outcome is unknown") from exc
    return "sent"

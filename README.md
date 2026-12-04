# Problem 22: Cloud Metric Anomaly Detection and Alerting

This code-only lab analyzes AWS CloudWatch metrics against a recent historical baseline and prepares Slack alerts with predefined troubleshooting actions. It defaults to synthetic offline data and a dry run. No AWS resources are changed and no real Slack notifications are sent during testing.

**Original problem:** Query cloud monitoring metrics, detect anomalies using simple statistical methods, and post alerts with recommended actions. This implementation uses AWS CloudWatch and Slack.

## Architecture

```mermaid
flowchart LR
  F[Synthetic fixture] --> A[Metric analysis]
  C[CloudWatch GetMetricData] -->|explicit live mode| A
  A --> D[Per-series Z-score]
  D --> R[JSON report]
  D --> P[Slack Block Kit payload]
  P -->|explicit live send| S[Slack incoming webhook]
```

The project is in `aws-cloudwatch-anomaly-detector/`. `main.py` coordinates analysis; `cloudwatch.py` retrieves paginated metric data; `detector.py` calculates the baseline; and `slack_notifier.py` builds and optionally sends alerts. The `config`, `examples`, and `tests` directories contain sample settings, synthetic data and mocked tests. The repository has one root CI workflow.

## Requirements and setup

Install Python 3.12 and the pinned dependencies. From `coding-clinic\aws-cloudwatch-anomaly-detector`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py --input examples/anomalous-metrics.json
python main.py --input examples/normal-metrics.json
python main.py --input examples/anomalous-metrics.json --output report.json
ruff check .
python -m pytest -q
```

The default without arguments also reads the anomalous synthetic fixture. Offline runs never initialize a Boto3 client or make Slack requests. The fixture reference time is `2026-01-01T02:00:00Z`; timestamps and fictional identifiers are simulated. The example report was generated from that fixture. The normal example produces two NORMAL results; the anomalous example produces one CRITICAL result and one NORMAL result.

## Configuration and detection

Edit `config/settings.json` to set the region, period, lookback, minimum baseline points, thresholds and metric series. Each series defines its namespace, name, statistic, unit, dimensions, anomaly direction and recommended actions. Each series is analyzed separately. The example covers EC2 CPU utilization and Application Load Balancer target response time. Replace fictional resource identifiers with your own only when preparing an authorized live run.

CloudWatch collection uses `GetMetricData`, aligned UTC time windows and the exclusive end time to select completed periods. It follows pagination, sorts timestamps and deduplicates equal timestamps; missing measurements are never replaced by zero. Incomplete CloudWatch results and API errors fail the run. The latest point must be no older than two configured periods relative to the aligned end time. Offline fixtures use their own reference time so results are repeatable.

The latest point is excluded from the baseline. The detector calculates the population standard deviation and `(current - mean) / standard deviation`. For `high`, a positive score is compared with thresholds; `low` uses its inverse; `both` uses its absolute value. The reported Z-score remains signed. Defaults classify scores below 3 as NORMAL, 3 to below 4 as WARNING, and 4 or above as CRITICAL. Thresholds must be positive and critical must exceed warning.

Insufficient baseline points, stale points, and invalid numeric values produce `INSUFFICIENT_DATA`, `STALE_DATA`, or `INVALID_DATA`, not NORMAL. With a constant baseline, a deviation in the configured direction is reported as `CONSTANT_BASELINE_DEVIATION`, with an undefined Z-score. It is included in the report but is not sent to Slack automatically. Review these statuses separately from warning and critical alerts. Statistical thresholds can generate false positives or miss incidents; evaluate seasonality, sample size, missing data and operational context before production use.

## Alerts and future live use

Only WARNING and CRITICAL results produce Slack payloads. The report includes severity, timestamp, metric, dimensions, region, current value, historical mean, standard deviation, signed Z-score, recommended actions and notification status. Recommendations are taken from configuration and never execute remediation.

Future authorized read-only collection:

```powershell
python main.py --live --output report.json
```

Future authorized Slack delivery requires live collection and an environment variable:

```powershell
$env:SLACK_WEBHOOK_URL = "<your Slack incoming webhook URL>"
python main.py --live --send-alerts --output report.json
```

Do not place a real webhook in source control or shell history. Use an approved secret manager for production. The notifier accepts HTTPS Slack webhook hosts, verifies TLS by default, uses a timeout, blocks redirects, and does not retry ambiguous failures. It reports errors without printing the webhook URL. `--input` cannot be combined with `--live`, and `--send-alerts` requires `--live`; synthetic fixtures cannot trigger delivery. An anomaly is a successful analysis and returns exit code 0; configuration, collection and delivery failures return nonzero. Insufficient, stale and invalid data appear as explicit report statuses and require operational attention.

## Security and operations

Use temporary AWS credentials or an IAM role with only the read-only `cloudwatch:GetMetricData` permission required for authorized metrics. CloudWatch access may need resource scope `*` where the API does not support resource-level authorization; apply applicable IAM conditions and organization controls. Never put AWS credentials or real Slack URLs in the repository. Reports include resource identifiers and operational details, so store them with appropriate access restrictions. The workflow uses read-only repository permissions and contains no AWS or Slack secrets.

Repeated analysis of identical inputs and settings produces the same results, deduplicates timestamps, and makes no AWS changes. Dry-run execution does not make network calls. Live collection reads CloudWatch; only `--send-alerts` writes to Slack. There is no alert deduplication or persistent notification state: repeated live runs can send repeated alerts. Add durable deduplication and operational monitoring before scheduling frequent production runs.

## CI and limitations

The root GitHub Actions workflow runs Ruff, mocked Pytest tests, JSON validation and both offline examples. It checks that normal results remain NORMAL and the synthetic anomaly remains CRITICAL without sending a notification. It does not authenticate to AWS or Slack. The live API and Slack delivery paths have mocked tests but have not been tested against live services.

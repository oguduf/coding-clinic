# Code Clinic — Problem 19

## Problem 19: Security Hub Findings Prioritization and Jira Automation

This lab reads AWS Security Hub findings, filters out resolved or archived records, deduplicates updates, and scores each finding using its severity and configured asset criticality. It can produce a local JSON dry-run report or, only when explicitly enabled, create Jira Cloud issues. It does not remediate AWS resources.

### Architecture

```mermaid
flowchart LR
  F[ASFF fixture or Security Hub] --> C[Filter active unresolved]
  C --> D[Deduplicate ProductArn + Id]
  D --> P[Severity + asset criticality score]
  P --> R[JSON report / dry run]
  P -->|explicit live write| J[Jira search by stable label]
  J -->|not found| I[Create Jira issue]
```

### Project location and files

The implementation is in `aws-securityhub-jira-automation/`. Its CLI and library modules are deliberately small: `main.py` coordinates the workflow, `securityhub.py` collects and filters ASFF findings, `prioritizer.py` scores and sorts them, and `jira_client.py` talks to Jira. Synthetic inputs and the mocked test suite are in `examples/` and `tests/`.

### Prerequisites

- Python 3.12+
- For AWS reads only: AWS CLI or another supported credential provider with Security Hub enabled in the configured regions and `securityhub:GetFindings` permission.
- For ticket writes only: Jira Cloud project access and an API token. Configure `JIRA_BASE_URL`, `JIRA_EMAIL`, and `JIRA_API_TOKEN` in the process environment. Never commit `.env` or credentials.

Install and run the offline workflow from the project directory:

```powershell
cd aws-securityhub-jira-automation
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py --output report.json
python -m pytest -q
ruff check .
```

The default reads only `examples/findings.json`; it makes no AWS or Jira client and creates no tickets. `--input path.json` selects another ASFF JSON fixture. To collect live findings without writing tickets, explicitly pass `--live`. To enable ticket writes, pass both `--live --create-tickets`; those flags are intentionally separate from the default path. `--input` and `--live` cannot be combined. Example live commands:

```powershell
python main.py --live --output report.json
$env:JIRA_BASE_URL = "https://your-domain.atlassian.net"
$env:JIRA_EMAIL = "your.name@example.com"
$env:JIRA_API_TOKEN = "<your Jira API token>"
python main.py --live --create-tickets --output report.json
```

The last command writes to Jira. Review the dry-run report first and verify project configuration before enabling it. The code uses the configured project and issue type (`SEC` / `Task` in the sample); change them to values that exist in your Jira site.

### Scoring and deduplication

Severity maps to Critical=4, High=3, Medium=2, Low=1, Informational=0. Asset criticality maps to Critical=4, High=3, Medium=2, Low=1. The highest configured resource criticality is used; unlisted resources use `default_asset_criticality`. The two values are added, then mapped: 7â€“8=P1, 5â€“6=P2, 3â€“4=P3, 0â€“2=P4. Only configured ticket priorities are eligible, and informational findings are excluded by default. Unsupported severity fails closed.

The collector requests active NEW/NOTIFIED findings and paginates every configured region. Filtering is repeated locally. Records sharing `ProductArn` and `Id` collapse to their newest `UpdatedAt`. Jira idempotency uses a stable SHA-256-derived label; the tool searches the configured project before issue creation. Search errors stop creation for that finding. Issue creation is never automatically retried because a network timeout can leave the write outcome ambiguous. Check Jira for the label before manually retrying an uncertain create.

### Configuration and report

Edit `config/settings.json` to set AWS regions, Jira project and issue type, the ticket priority allowlist, default asset criticality, resource criticality overrides, and timeout/retry settings. Resource IDs in the sample map and findings are synthetic examples; replace them with your own resource identifiers. `examples/report.example.json` illustrates the report shape. A generated report includes counts, scored findings, ticket status, and any per-finding errors. Treat reports as security data: they can contain account IDs and vulnerability details. Store them with restricted access and do not publish them.

### Security, reliability, and limits

- Offline by default. AWS access requires `--live`; Jira writes additionally require `--create-tickets` and environment credentials.
- No automatic AWS remediation is performed. Jira API calls use HTTPS certificate verification and bounded timeouts; secrets are not included in logs or reports.
- The IAM permission should be read-only and limited to `securityhub:GetFindings` in the intended accounts/regions. Use short-lived AWS credentials or an assumed role in production.
- Jira API tokens are secrets. Use a secret manager in CI/production, least-privilege project permissions, and token rotation. Avoid shell history when entering real secrets.
- The pre-create Jira search reduces duplicate issues but is not an atomic uniqueness guarantee. Concurrent runs can race; for stronger guarantees, serialize the job or add a Jira-side uniqueness mechanism.
- API pagination, transient Jira search retries, and stable labels support repeat runs. Issue creation has no retry after uncertain outcomes to avoid duplicate writes.
- Scoring is a transparent lab heuristic, not a substitute for exploitability, exposure, business impact, or vulnerability context. Calibrate and review thresholds before operational use.
- The sample CI workflow runs lint, unit tests, JSON validation, and the offline CLI. It has no cloud credentials and never writes to Jira.

### Continuous integration

The repository has one root workflow at `.github/workflows/ci.yml`. It runs for pushes and pull requests to `main` and `dev`, using Python 3.12. Its checks are Ruff linting, pytest with mocked AWS/Jira behavior, JSON parsing, and an offline CLI smoke run. No AWS or Jira secrets are configured in CI.


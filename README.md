# Problem 20: Automated Git Secret Detection and Prevention

This code-only lab uses Gitleaks and pre-commit to detect hardcoded secrets in staged application and infrastructure code. GitHub Actions scans the full available Git history as a second security gate. No cloud resources are created.

**Original problem:** Develop a Git pre-commit hook or CI step that scans infrastructure and application code for hardcoded secrets and blocks the commit.

Credentials accidentally committed to Git may remain in history after they are removed from a file. A local hook gives developers early feedback; CI provides a central check when hooks are bypassed.

```mermaid
flowchart LR
  A[Staged code] --> B[pre-commit and Gitleaks]
  B -->|clean| C[Commit allowed]
  B -->|finding| D[Commit blocked]
  C --> E[GitHub Actions history scan]
```

## Files

- `.gitleaks.toml`: default detection rules plus one organization-specific example rule.
- `.pre-commit-config.yaml`: pinned official Gitleaks hook at the Git repository root.
- `.github/workflows/ci.yml`: lint, tests, and history scan.
- `git-secrets-prevention/examples/`: safe application, Terraform, and YAML examples.
- `git-secrets-prevention/tests/`: temporary fixture and Git integration tests.

## Prerequisites and installation

Install Git, Python 3.12, Go, pre-commit dependencies, and Gitleaks 8.24.2. The official Gitleaks pre-commit hook builds its pinned release using Go. Install the Gitleaks CLI separately for manual scans and tests. On Windows download the Windows x64 archive from the [v8.24.2 release](https://github.com/gitleaks/gitleaks/releases/tag/v8.24.2), extract `gitleaks.exe`, and put it on your PATH. On Linux download the matching archive from that release, extract `gitleaks`, and put it on your PATH. Verify the download using the published checksums before installing.

From the repository root in PowerShell:

```powershell
python -m pip install -r git-secrets-prevention/requirements.txt
gitleaks version
pre-commit install
ruff check git-secrets-prevention
yamllint -d "{extends: default, rules: {line-length: disable, truthy: disable}}" .pre-commit-config.yaml .github/workflows/ci.yml git-secrets-prevention/examples/config.yaml
python -m unittest discover -s git-secrets-prevention/tests -v
pre-commit run --all-files
gitleaks dir . --config .gitleaks.toml --redact
```

Install the hook in each developer's clone. The official hook scans staged changes using the repository configuration, redacts values, and returns a failure when it finds a secret; Git then blocks the commit. A clean change passes. A rejected change displays `Detect hardcoded secrets ... Failed`; remove the exposed value and use a secret manager before staging again. `pre-commit run --all-files` runs the configured hook, but the hook itself checks staged changes. For a scan of all current files use `gitleaks dir`; `gitleaks git . --config .gitleaks.toml --redact` scans Git history.

## Rules and CI

The configuration extends Gitleaks built-in rules and adds a narrow synthetic token format for demonstrating custom rules. Gitleaks relies on patterns and cannot detect every secret. Review false positives carefully; use narrowly scoped, reviewed exceptions rather than broad directory allowlists.

The workflow checks out full history, installs pinned Gitleaks and Python dependencies, runs lint and isolated tests, and scans history with redacted output. Configure the workflow as a required status check in GitHub branch protection separately. Local hooks can be bypassed, so CI is an additional gate.

## Security and operations

Tests assemble nonfunctional example credentials at runtime in temporary directories and use a temporary Git repository; they do not commit test credentials to this repository. The Terraform sample creates no resources. Its `sensitive` flag redacts some output but does not encrypt values or remove them from Terraform state. The sample YAML names environment variables; the application must resolve them. Supply environment values from an approved secret manager in production.

If a real credential is exposed, revoke or rotate it immediately. Removing it from the latest file does not remove it from Git history. Restrict access to CI output and use the workflow's read-only permissions. Do not publish unredacted scan reports.

Scans do not rewrite source files or history, and reinstalling the hook replaces the same hook rather than adding duplicate executions. Identical inputs and rules should produce consistent results. Pattern detection has false negatives and false positives, and a history scan may reveal existing findings requiring separate investigation. Future improvements include managed secret storage, reviewed rule updates, and regular scanning of additional repositories.

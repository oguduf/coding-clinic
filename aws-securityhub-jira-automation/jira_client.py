"""Jira Cloud API client. Credentials are read only when ticket creation is requested."""
from __future__ import annotations
import os, time
from typing import Any
from urllib.parse import urlparse
import requests

class JiraError(RuntimeError):
    pass

class JiraClient:
    def __init__(self, base_url: str | None = None, email: str | None = None, api_token: str | None = None, timeout: int = 15, retries: int = 3, session: Any = None):
        self.base_url = (base_url or os.environ.get("JIRA_BASE_URL", "")).rstrip("/")
        self.email = email or os.environ.get("JIRA_EMAIL", "")
        self.api_token = api_token or os.environ.get("JIRA_API_TOKEN", "")
        if urlparse(self.base_url).scheme != "https" or not urlparse(self.base_url).netloc:
            raise JiraError("JIRA_BASE_URL must be a valid HTTPS URL")
        if not self.email or not self.api_token:
            raise JiraError("JIRA_EMAIL and JIRA_API_TOKEN are required")
        self.timeout, self.retries = timeout, retries
        self.session = session or requests.Session()
        self.session.auth = (self.email, self.api_token)
        self.session.headers.update({"Accept": "application/json", "Content-Type": "application/json"})

    def _search(self, payload: dict[str, Any]) -> requests.Response:
        # This POST endpoint is semantically a read. Retry only bounded transient failures.
        for attempt in range(self.retries):
            try:
                response = self.session.post(self.base_url + "/rest/api/3/search/jql", json=payload, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt + 1 == self.retries:
                    raise JiraError("Jira search request failed") from exc
                time.sleep(min(2 ** attempt, 4)); continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 < self.retries:
                    time.sleep(min(2 ** attempt, 4)); continue
            if not response.ok:
                raise JiraError(f"Jira search failed with HTTP {response.status_code}")
            return response
        raise JiraError("Jira search exhausted retries")

    def find_existing(self, project_key: str, label: str) -> str | None:
        response = self._search({"jql": f'project = "{project_key}" AND labels = "{label}"', "fields": ["key"], "maxResults": 1})
        issues = response.json().get("issues", [])
        return issues[0].get("key") if issues else None

    def create_issue(self, project_key: str, issue_type: str, finding: dict[str, Any]) -> str:
        description = "\n".join(f"{key}: {finding.get(key, 'Not provided')}" for key in ("Title", "Description", "Severity", "AssetCriticality", "RiskScore", "Priority", "Region", "AwsAccountId", "Id", "TrackingId"))
        payload = {"fields": {"project": {"key": project_key}, "issuetype": {"name": issue_type}, "summary": f'[{finding["Priority"]}] {finding.get("Title", finding["Id"])}', "description": {"version": 1, "type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": description[:30000]}]}]}, "labels": [finding["TrackingId"], "securityhub-automation"], "priority": {"name": finding.get("JiraPriority", "Medium")}}}
        try:
            response = self.session.post(self.base_url + "/rest/api/3/issue", json=payload, timeout=self.timeout)
        except requests.RequestException as exc:
            # Creation is intentionally never retried: a timeout may hide a successful write.
            raise JiraError("Jira issue creation outcome is unknown; check Jira before retrying") from exc
        if not response.ok:
            raise JiraError(f"Jira issue creation failed with HTTP {response.status_code}")
        key = response.json().get("key")
        if not key:
            raise JiraError("Jira issue creation response omitted the issue key")
        return key


"""Read active, unresolved AWS Security Hub findings."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any


def is_active_unresolved(finding: dict[str, Any]) -> bool:
    return finding.get("RecordState") == "ACTIVE" and finding.get("Workflow", {}).get("Status") in {"NEW", "NOTIFIED"}


def deduplicate_findings(findings: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Keep the newest record per stable Security Hub ProductArn + Id pair."""
    rows = list(findings)
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for finding in rows:
        product, finding_id = finding.get("ProductArn"), finding.get("Id")
        if not product or not finding_id:
            raise ValueError("Finding must include ProductArn and Id")
        key = (product, finding_id)
        current = newest.get(key)
        if current is None or str(finding.get("UpdatedAt", "")) > str(current.get("UpdatedAt", "")):
            newest[key] = finding
    return list(newest.values()), len(rows) - len(newest)


def collect_findings(regions: Iterable[str], client_factory: Callable[[str], Any] | None = None) -> list[dict[str, Any]]:
    """Collect all pages from each region. Client construction is live-only and lazy."""
    if client_factory is None:
        import boto3
        def client_factory(region: str) -> Any:
            return boto3.client("securityhub", region_name=region)
    result: list[dict[str, Any]] = []
    filters = {
        "RecordState": [{"Value": "ACTIVE", "Comparison": "EQUALS"}],
        "WorkflowStatus": [
            {"Value": "NEW", "Comparison": "EQUALS"},
            {"Value": "NOTIFIED", "Comparison": "EQUALS"},
        ],
    }
    for region in regions:
        client = client_factory(region)
        token = None
        while True:
            args: dict[str, Any] = {"Filters": filters, "MaxResults": 100}
            if token:
                args["NextToken"] = token
            response = client.get_findings(**args)
            for finding in response.get("Findings", []):
                normalized = dict(finding)
                normalized.setdefault("Region", region)
                if is_active_unresolved(normalized):
                    result.append(normalized)
            token = response.get("NextToken")
            if not token:
                break
    return result


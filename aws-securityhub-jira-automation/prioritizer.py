"""Deterministic severity and resource criticality scoring."""
from __future__ import annotations
import hashlib
from typing import Any

SEVERITY = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "INFORMATIONAL": 0}
CRITICALITY = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}
PRIORITY = [(7, "P1"), (5, "P2"), (3, "P3"), (0, "P4")]

def tracking_id(finding: dict[str, Any]) -> str:
    value = f'{finding.get("ProductArn", "")}\0{finding.get("Id", "")}'
    return "finding-" + hashlib.sha256(value.encode()).hexdigest()[:32]

def prioritize(finding: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    severity_name = str(finding.get("Severity", {}).get("Label", "UNKNOWN")).upper()
    if severity_name not in SEVERITY:
        raise ValueError(f"Unsupported finding severity: {severity_name}")
    criticalities = settings.get("asset_criticality", {})
    values = [str(criticalities.get(resource.get("Id"), "")).upper() for resource in finding.get("Resources", [])]
    asset = max(values, key=lambda value: CRITICALITY.get(value, 0), default="")
    if asset not in CRITICALITY:
        asset = str(settings.get("default_asset_criticality", "MEDIUM")).upper()
    score = SEVERITY[severity_name] + CRITICALITY[asset]
    priority = next(label for minimum, label in PRIORITY if score >= minimum)
    out = dict(finding)
    out.update({"AssetCriticality": asset, "RiskScore": score, "Priority": priority, "TrackingId": tracking_id(finding)})
    allowed = settings.get("ticket_priorities", ["P1", "P2"])
    out["TicketEligible"] = priority in allowed and (severity_name != "INFORMATIONAL" or settings.get("include_informational", False))
    return out

def prioritize_all(findings: list[dict[str, Any]], settings: dict[str, Any]) -> list[dict[str, Any]]:
    rank = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
    return sorted((prioritize(item, settings) for item in findings), key=lambda f: (-f["RiskScore"], rank[f["Priority"]], f.get("Id", ""), f.get("ProductArn", "")))

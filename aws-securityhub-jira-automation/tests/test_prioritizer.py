"""Offline prioritization tests."""
import json
from pathlib import Path
import pytest
from prioritizer import prioritize, prioritize_all, tracking_id
SETTINGS=json.loads((Path(__file__).parents[1]/"config/settings.json").read_text(encoding="utf-8-sig"))

def item(severity="HIGH", resource="arn:aws:s3:::example-prod-bucket"):
    return {"ProductArn":"product","Id":"one","Severity":{"Label":severity},"Resources":[{"Id":resource}]}

def test_score_priority_and_stable_label():
    result=prioritize(item(), SETTINGS)
    assert (result["RiskScore"],result["Priority"])==(7,"P1")
    assert result["TrackingId"]==tracking_id(item())

def test_fallback_criticality_and_ticket_allowlist():
    result=prioritize(item("MEDIUM","unknown-resource"),SETTINGS)
    assert result["AssetCriticality"]=="MEDIUM"
    assert result["Priority"]=="P3" and not result["TicketEligible"]

def test_highest_matching_asset_criticality_wins():
    value=item("LOW","unknown"); value["Resources"].append({"Id":"arn:aws:s3:::example-prod-bucket"})
    assert prioritize(value,SETTINGS)["AssetCriticality"]=="CRITICAL"

def test_unknown_severity_fails_closed():
    with pytest.raises(ValueError): prioritize(item("UNKNOWN"),SETTINGS)

def test_sort_is_deterministic():
    rows=prioritize_all([item("MEDIUM"),item("CRITICAL")],SETTINGS)
    assert rows[0]["RiskScore"] >= rows[1]["RiskScore"]

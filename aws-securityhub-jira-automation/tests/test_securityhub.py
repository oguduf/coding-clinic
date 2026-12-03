"""Offline tests for Security Hub finding filtering and deduplication."""
import pytest
from securityhub import collect_findings, deduplicate_findings, is_active_unresolved

def finding(id, updated="2026-01-01T00:00:00Z", status="NEW", record="ACTIVE"):
    return {"Id":id,"ProductArn":"product","UpdatedAt":updated,"Workflow":{"Status":status},"RecordState":record}

def test_filters_resolved_and_archived():
    assert is_active_unresolved(finding("a"))
    assert not is_active_unresolved(finding("b", status="RESOLVED"))
    assert not is_active_unresolved(finding("c", record="ARCHIVED"))

def test_deduplicates_using_latest_update():
    result, duplicate_count = deduplicate_findings([finding("a"), finding("a", "2026-02-01T00:00:00Z")])
    assert duplicate_count == 1
    assert result[0]["UpdatedAt"].startswith("2026-02")

def test_requires_stable_identity():
    with pytest.raises(ValueError): deduplicate_findings([{"Id":"missing-product"}])

def test_collects_pages_and_regions():
    class Fake:
        def __init__(self, region): self.region, self.calls, self.arguments = region, 0, []
        def get_findings(self, **kwargs):
            self.arguments.append(kwargs)
            self.calls += 1
            return {"Findings":[finding(f"{self.region}-{self.calls}")], **({"NextToken":"next"} if self.calls == 1 else {})}
    clients=[]
    def factory(region):
        client=Fake(region); clients.append(client); return client
    found=collect_findings(["us-east-1","us-west-2"], factory)
    assert len(found)==4 and len(clients)==2
    assert all("WorkflowStatus" in client.arguments[0]["Filters"] for client in clients)
    assert clients[0].arguments[1]["NextToken"] == "next"


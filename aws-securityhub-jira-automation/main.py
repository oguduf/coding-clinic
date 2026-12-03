"""Offline-first Security Hub to Jira workflow."""
from __future__ import annotations
import argparse, json, os, sys
from pathlib import Path
from typing import Any
from securityhub import collect_findings, deduplicate_findings, is_active_unresolved
from prioritizer import prioritize_all
from jira_client import JiraClient, JiraError

def load_json(path: str) -> Any:
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)

def write_report(path: str, report: dict[str, Any]) -> None:
    target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2); handle.write("\n")

def run(args: argparse.Namespace) -> int:
    settings = load_json(args.config)
    if args.live and args.input:
        raise ValueError("--input cannot be used with --live")
    if args.create_tickets and not args.live:
        raise ValueError("--create-tickets requires --live; fixture input is always dry-run")
    raw = collect_findings(settings["regions"]) if args.live else load_json(args.input or "examples/findings.json")
    input_count = len(raw)
    active = [f for f in raw if is_active_unresolved(f)]
    # Pass a concrete list so the duplicate count remains valid for any iterable.
    deduped, duplicates = deduplicate_findings(active)
    scored = prioritize_all(deduped, settings)
    for finding in scored:
        finding["JiraPriority"] = settings.get("jira_priority_mapping", {}).get(finding["Priority"], "Medium")
    failed: list[dict[str, str]] = []
    if args.create_tickets:
        jira = JiraClient(timeout=settings.get("jira_timeout_seconds", 15), retries=settings.get("jira_search_retries", 3))
        for finding in scored:
            if not finding["TicketEligible"]:
                finding["TicketStatus"] = "ineligible"
                continue
            try:
                existing = jira.find_existing(settings["jira_project_key"], finding["TrackingId"])
                if existing:
                    finding.update(TicketStatus="existing", TicketKey=existing)
                else:
                    key = jira.create_issue(settings["jira_project_key"], settings["jira_issue_type"], finding)
                    finding.update(TicketStatus="created", TicketKey=key)
            except JiraError as exc:
                finding["TicketStatus"] = "failed"
                failed.append({"TrackingId": finding["TrackingId"], "error": str(exc)})
    else:
        for finding in scored:
            finding["TicketStatus"] = "would_create" if finding["TicketEligible"] else "ineligible"
    report = {"mode": "live-write" if args.create_tickets else "live-read" if args.live else "offline-dry-run", "counts": {"input": input_count, "active_unresolved": len(active), "excluded": input_count-len(active), "duplicates": duplicates, "unique": len(scored), "ticket_eligible": sum(f["TicketEligible"] for f in scored), "created": sum(f.get("TicketStatus")=="created" for f in scored), "existing": sum(f.get("TicketStatus")=="existing" for f in scored), "failed": len(failed)}, "findings": scored, "errors": failed}
    if args.output:
        write_report(args.output, report)
    print(json.dumps({"mode": report["mode"], "counts": report["counts"], "report": args.output}, indent=2))
    return 1 if failed else 0

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Prioritize AWS Security Hub findings and optionally create Jira issues")
    p.add_argument("--config", default="config/settings.json")
    p.add_argument("--input", help="Offline ASFF JSON fixture (default: examples/findings.json)")
    p.add_argument("--output", help="Optional JSON report path")
    p.add_argument("--live", action="store_true", help="Read findings from configured AWS regions")
    p.add_argument("--create-tickets", action="store_true", help="Create Jira issues; requires --live")
    return p

if __name__ == "__main__":
    try:
        raise SystemExit(run(parser().parse_args()))
    except (ValueError, KeyError, OSError, json.JSONDecodeError, JiraError) as exc:
        print(f"error: {exc}", file=sys.stderr); raise SystemExit(2)


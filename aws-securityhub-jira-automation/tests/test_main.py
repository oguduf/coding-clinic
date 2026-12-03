"""CLI tests stay offline and never instantiate cloud clients."""
import json
from pathlib import Path
import pytest
import main

def test_default_mode_writes_offline_report(tmp_path, monkeypatch):
    monkeypatch.chdir(Path(__file__).parents[1])
    output=tmp_path/"report.json"
    args=main.parser().parse_args(["--output",str(output)])
    assert main.run(args)==0
    report=json.loads(output.read_text())
    assert report["mode"]=="offline-dry-run"
    assert report["counts"]["duplicates"]==1
    assert report["counts"]["excluded"]==2
    assert report["counts"]["created"]==0

def test_offline_run_does_not_construct_aws_or_jira(tmp_path,monkeypatch):
    monkeypatch.chdir(Path(__file__).parents[1])
    monkeypatch.setattr(main,"collect_findings",lambda *_: pytest.fail("AWS client called"))
    monkeypatch.setattr(main,"JiraClient",lambda **_: pytest.fail("Jira client called"))
    assert main.run(main.parser().parse_args([]))==0

def test_ticket_writes_require_live_mode():
    with pytest.raises(ValueError,match="requires --live"):
        main.run(main.parser().parse_args(["--create-tickets"]))

def test_live_input_conflict_rejected():
    with pytest.raises(ValueError,match="cannot be used"):
        main.run(main.parser().parse_args(["--live","--input","fixture.json"]))

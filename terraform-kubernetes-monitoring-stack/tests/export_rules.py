"""Export PrometheusRule groups from Helm values for promtool."""
import sys
from pathlib import Path
import yaml

root = Path(__file__).resolve().parents[1]
if len(sys.argv) != 2:
    raise SystemExit("Usage: python tests/export_rules.py <output-path>")
values = yaml.safe_load((root / "modules/monitoring/alert-rules.yaml").read_text(encoding="utf-8"))
rules = {"groups": values["additionalPrometheusRulesMap"]["clinic"]["groups"]}
Path(sys.argv[1]).write_text(yaml.safe_dump(rules, sort_keys=False), encoding="utf-8")

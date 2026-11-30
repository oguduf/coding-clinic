import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from jsonschema import validate as validate_schema

PROJECT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads(
    (PROJECT / "schemas/networkpolicy-v1.schema.json").read_text(encoding="utf-8-sig")
)
sys.path.insert(0, str(PROJECT))

from generator import (  # noqa: E402
    IntentError,
    generate_policies,
    load_intent,
    validate_intent,
    write_policies,
)


@pytest.fixture
def intent():
    return {
        "namespace": "production",
        "services": {
            "frontend": {"labels": {"app": "frontend"}},
            "backend": {"labels": {"app": "backend"}},
            "database": {"labels": {"app": "database"}},
        },
        "connections": [
            {"from": "frontend", "to": "backend", "port": 8080, "protocol": "TCP"},
            {"from": "backend", "to": "database", "port": 5432, "protocol": "TCP"},
        ],
        "dns": {"enabled": True, "namespace": "kube-system", "labels": {"k8s-app": "kube-dns"}},
    }


def policy_by_name(policies):
    return {
        policy["metadata"]["name"].removesuffix("-networkpolicy"): policy for policy in policies
    }


def test_example_generates_one_policy_per_service_with_namespace():
    policies = generate_policies(load_intent(PROJECT / "examples/intent.yaml"))
    assert len(policies) == 3
    assert all(item["metadata"]["namespace"] == "production" for item in policies)
    assert {item["kind"] for item in policies} == {"NetworkPolicy"}
    assert all(item["apiVersion"] == "networking.k8s.io/v1" for item in policies)


def test_selectors_and_connection_directions_are_correct(intent):
    policies = policy_by_name(generate_policies(intent))
    assert policies["frontend"]["spec"]["podSelector"]["matchLabels"] == {"app": "frontend"}
    frontend = policies["frontend"]["spec"]
    assert frontend["ingress"] == []
    assert frontend["egress"][0]["to"][0]["podSelector"]["matchLabels"] == {"app": "backend"}
    assert frontend["egress"][0]["ports"] == [{"protocol": "TCP", "port": 8080}]
    backend = policies["backend"]["spec"]
    assert backend["ingress"][0]["from"][0]["podSelector"]["matchLabels"] == {"app": "frontend"}
    assert backend["egress"][0]["to"][0]["podSelector"]["matchLabels"] == {"app": "database"}
    database = policies["database"]["spec"]
    assert database["ingress"][0]["from"][0]["podSelector"]["matchLabels"] == {"app": "backend"}
    assert not any(
        rule.get("to", [{}])[0].get("podSelector", {}).get("matchLabels") == {"app": "database"}
        for rule in frontend["egress"]
    )


def test_dns_is_restricted_to_namespace_and_pod_labels(intent):
    for policy in generate_policies(intent):
        dns_rule = policy["spec"]["egress"][-1]
        peer = dns_rule["to"][0]
        assert peer["namespaceSelector"]["matchLabels"] == {
            "kubernetes.io/metadata.name": "kube-system"
        }
        assert peer["podSelector"]["matchLabels"] == {"k8s-app": "kube-dns"}
        assert dns_rule["ports"] == [
            {"protocol": "TCP", "port": 53},
            {"protocol": "UDP", "port": 53},
        ]


def test_dns_disabled_and_empty_rules_are_default_deny(intent):
    intent["dns"] = {"enabled": False}
    intent["connections"] = []
    for policy in generate_policies(intent):
        assert policy["spec"]["policyTypes"] == ["Ingress", "Egress"]
        assert policy["spec"]["ingress"] == []
        assert policy["spec"]["egress"] == []


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda doc: doc["connections"][0].update(to="missing"), "unknown destination"),
        (lambda doc: doc["connections"][0].update(port=65536), "port"),
        (lambda doc: doc["connections"][0].update(port=True), "port"),
        (lambda doc: doc["connections"][0].update(protocol="SCTP"), "protocol"),
        (lambda doc: doc["services"]["frontend"].update(labels={}), "non-empty"),
        (lambda doc: doc.update(namespace="Bad Namespace"), "namespace"),
        (lambda doc: doc["dns"].update(labels={}), "dns.labels"),
    ],
)
def test_invalid_intent_is_rejected(intent, mutate, message):
    changed = copy.deepcopy(intent)
    mutate(changed)
    with pytest.raises(IntentError, match=message):
        validate_intent(changed)


def test_duplicate_connections_are_deduplicated(intent):
    intent["connections"].append(copy.deepcopy(intent["connections"][0]))
    frontend = policy_by_name(generate_policies(intent))["frontend"]["spec"]
    backend_rule = next(
        rule
        for rule in frontend["egress"]
        if rule.get("to", [{}])[0].get("podSelector", {}).get("matchLabels") == {"app": "backend"}
    )
    assert len(backend_rule["ports"]) == 1


def test_overlapping_service_selectors_are_rejected(intent):
    intent["services"]["backend"]["labels"] = {"tier": "app"}
    with pytest.raises(IntentError, match="may overlap"):
        validate_intent(intent)


def test_invalid_yaml_is_rejected(tmp_path):
    invalid = tmp_path / "invalid.yaml"
    invalid.write_text("namespace: [unclosed", encoding="utf-8")
    with pytest.raises(IntentError, match="valid YAML"):
        load_intent(invalid)


def test_generation_is_deterministic_and_yaml_round_trips(intent, tmp_path):
    first = yaml.safe_dump_all(generate_policies(intent), sort_keys=False)
    second = yaml.safe_dump_all(generate_policies(copy.deepcopy(intent)), sort_keys=False)
    assert first == second
    output = tmp_path / "policies.yaml"
    write_policies(generate_policies(intent), output)
    parsed = list(yaml.safe_load_all(output.read_text(encoding="utf-8")))
    assert len(parsed) == 3
    before = output.read_text(encoding="utf-8")
    write_policies(generate_policies(intent), output)
    assert output.read_text(encoding="utf-8") == before


def test_generated_example_matches_and_validates_offline_schema():
    intent = load_intent(PROJECT / "examples/intent.yaml")
    generated = generate_policies(intent)
    rendered = yaml.safe_dump_all(
        generated,
        explicit_start=True,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
    )
    committed = (PROJECT / "examples/generated-networkpolicies.yaml").read_text(
        encoding="utf-8-sig"
    )
    assert rendered == committed
    for policy in yaml.safe_load_all(rendered):
        validate_schema(instance=policy, schema=SCHEMA)


def test_cli_writes_file_and_stdout_without_partial_output(tmp_path):
    example = PROJECT / "examples/intent.yaml"
    output = tmp_path / "output.yaml"
    result = subprocess.run(
        [
            sys.executable,
            str(PROJECT / "generator.py"),
            "--input",
            str(example),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert len(list(yaml.safe_load_all(output.read_text(encoding="utf-8")))) == 3
    stdout = subprocess.run(
        [sys.executable, str(PROJECT / "generator.py"), "--input", str(example)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert stdout.returncode == 0
    assert len(list(yaml.safe_load_all(stdout.stdout))) == 3


def test_invalid_cli_does_not_replace_existing_output(tmp_path):
    invalid = tmp_path / "invalid.yaml"
    invalid.write_text("namespace: invalid namespace", encoding="utf-8")
    output = tmp_path / "existing.yaml"
    output.write_text("keep this content", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            str(PROJECT / "generator.py"),
            "--input",
            str(invalid),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "error:" in result.stderr
    assert output.read_text(encoding="utf-8") == "keep this content"

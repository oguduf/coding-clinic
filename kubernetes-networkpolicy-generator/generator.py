"""Generate least-privilege Kubernetes NetworkPolicies from YAML intent."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml


class IntentError(ValueError):
    """Raised when an intent document is invalid."""


DNS_LABEL = re.compile(r"^[a-z0-9](?:[-a-z0-9]*[a-z0-9])?$")
LABEL_NAME = re.compile(r"^[A-Za-z0-9](?:[-_.A-Za-z0-9]*[A-Za-z0-9])?$")


def _valid_dns_label(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 63 and bool(DNS_LABEL.fullmatch(value))


def _validate_labels(labels: Any, context: str) -> dict[str, str]:
    if not isinstance(labels, dict) or not labels:
        raise IntentError(f"{context} must be a non-empty mapping of label keys to values")
    for key, value in labels.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise IntentError(f"{context} keys and values must be strings")
        if len(key) > 253 or "/" in key and len(key.rsplit("/", 1)[1]) > 63:
            raise IntentError(f"{context} contains an invalid label key: {key!r}")
        parts = key.split("/")
        if len(parts) > 2:
            raise IntentError(f"{context} contains an invalid label key: {key!r}")
        name = parts[-1]
        if len(name) > 63 or not LABEL_NAME.fullmatch(name):
            raise IntentError(f"{context} contains an invalid label key: {key!r}")
        if len(parts) == 2:
            prefix = parts[0]
            if len(prefix) > 253 or any(not _valid_dns_label(part) for part in prefix.split(".")):
                raise IntentError(f"{context} contains an invalid label key: {key!r}")
        if len(value) > 63 or value and not LABEL_NAME.fullmatch(value):
            raise IntentError(f"{context} contains an invalid label value for {key!r}")
    return dict(labels)


def validate_intent(document: Any) -> dict[str, Any]:
    """Validate and normalize a parsed intent mapping."""
    if not isinstance(document, dict):
        raise IntentError("intent document must be a YAML mapping")
    required = {"namespace", "services", "connections"}
    missing = required - document.keys()
    if missing:
        raise IntentError(f"missing required field(s): {', '.join(sorted(missing))}")
    namespace = document["namespace"]
    if not _valid_dns_label(namespace):
        raise IntentError("namespace must be a valid lowercase DNS label (1-63 characters)")

    raw_services = document["services"]
    if not isinstance(raw_services, dict) or not raw_services:
        raise IntentError("services must define at least one service")
    services: dict[str, dict[str, str]] = {}
    for name, config in raw_services.items():
        if not _valid_dns_label(name):
            raise IntentError(f"invalid service name: {name!r}")
        if not isinstance(config, dict) or "labels" not in config:
            raise IntentError(f"service {name!r} must define labels")
        services[name] = _validate_labels(config["labels"], f"service {name!r} labels")

    service_names = sorted(services)
    for index, left_name in enumerate(service_names):
        left = services[left_name]
        for right_name in service_names[index + 1 :]:
            right = services[right_name]
            # Selectors overlap when they have no conflicting shared key/value.
            if all(key not in right or right[key] == value for key, value in left.items()):
                raise IntentError(
                    f"service selectors for {left_name!r} and {right_name!r} may overlap"
                )

    raw_connections = document["connections"]
    if not isinstance(raw_connections, list):
        raise IntentError("connections must be a list")
    connections: set[tuple[str, str, int, str]] = set()
    for index, connection in enumerate(raw_connections):
        context = f"connections[{index}]"
        if isinstance(connection, (list, tuple)) and len(connection) == 4:
            source, destination, port, protocol = connection
        elif isinstance(connection, dict):
            allowed_fields = {"from", "to", "port", "protocol"}
            unknown = connection.keys() - allowed_fields
            if unknown:
                raise IntentError(
                    f"{context} contains unknown field(s): {', '.join(sorted(map(str, unknown)))}"
                )
            for field in allowed_fields:
                if field not in connection:
                    raise IntentError(f"{context} is missing required field {field!r}")
            source = connection["from"]
            destination = connection["to"]
            port = connection["port"]
            protocol = connection["protocol"]
        else:
            raise IntentError(f"{context} must be a mapping")
        if not isinstance(source, str) or source not in services:
            raise IntentError(f"{context} references unknown source service {source!r}")
        if not isinstance(destination, str) or destination not in services:
            raise IntentError(f"{context} references unknown destination service {destination!r}")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise IntentError(f"{context} port must be an integer between 1 and 65535")
        if protocol not in ("TCP", "UDP"):
            raise IntentError(f"{context} protocol must be TCP or UDP")
        connections.add((source, destination, port, protocol))

    dns = document.get("dns", {"enabled": False})
    if not isinstance(dns, dict) or not isinstance(dns.get("enabled"), bool):
        raise IntentError("dns.enabled must be a boolean")
    normalized_dns: dict[str, Any] = {"enabled": dns["enabled"]}
    if dns["enabled"]:
        dns_namespace = dns.get("namespace")
        if not _valid_dns_label(dns_namespace):
            raise IntentError("dns.namespace must be a valid lowercase DNS label")
        if "labels" not in dns:
            raise IntentError("dns.labels is required when DNS is enabled")
        normalized_dns.update(
            namespace=dns_namespace,
            labels=_validate_labels(dns["labels"], "dns.labels"),
        )

    return {
        "namespace": namespace,
        "services": services,
        "connections": sorted(connections),
        "dns": normalized_dns,
    }


def load_intent(path: str | Path) -> dict[str, Any]:
    """Read YAML safely and return the validated intent document."""
    try:
        with Path(path).open(encoding="utf-8") as stream:
            document = yaml.safe_load(stream)
    except (OSError, yaml.YAMLError) as error:
        raise IntentError(f"could not read valid YAML from {path}: {error}") from error
    validate_intent(document)
    return document


def _policy_name(service_name: str) -> str:
    suffix = "-networkpolicy"
    if len(service_name) + len(suffix) <= 63:
        return service_name + suffix
    digest = hashlib.sha256(service_name.encode()).hexdigest()[:8]
    return f"{service_name[: 63 - len(suffix) - 9]}-{digest}{suffix}"


def generate_policies(intent: dict[str, Any]) -> list[dict[str, Any]]:
    """Build one deterministic, bidirectional policy per service."""
    normalized = validate_intent(intent)
    services = normalized["services"]
    namespace = normalized["namespace"]
    ingress_sources: dict[str, dict[str, set[tuple[int, str]]]] = {name: {} for name in services}
    egress_destinations: dict[str, dict[str, set[tuple[int, str]]]] = {
        name: {} for name in services
    }
    for source, destination, port, protocol in normalized["connections"]:
        ingress_sources[destination].setdefault(source, set()).add((port, protocol))
        egress_destinations[source].setdefault(destination, set()).add((port, protocol))

    policies = []
    for service_name in sorted(services):
        ingress = []
        for source in sorted(ingress_sources[service_name]):
            ingress.append(
                {
                    "from": [{"podSelector": {"matchLabels": services[source]}}],
                    "ports": [
                        {"protocol": protocol, "port": port}
                        for port, protocol in sorted(ingress_sources[service_name][source])
                    ],
                }
            )
        egress = []
        for destination in sorted(egress_destinations[service_name]):
            egress.append(
                {
                    "to": [{"podSelector": {"matchLabels": services[destination]}}],
                    "ports": [
                        {"protocol": protocol, "port": port}
                        for port, protocol in sorted(egress_destinations[service_name][destination])
                    ],
                }
            )
        if normalized["dns"]["enabled"]:
            dns = normalized["dns"]
            egress.append(
                {
                    "to": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {"kubernetes.io/metadata.name": dns["namespace"]}
                            },
                            "podSelector": {"matchLabels": dns["labels"]},
                        }
                    ],
                    "ports": [
                        {"protocol": "TCP", "port": 53},
                        {"protocol": "UDP", "port": 53},
                    ],
                }
            )
        policies.append(
            {
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": {"name": _policy_name(service_name), "namespace": namespace},
                "spec": {
                    "podSelector": {"matchLabels": services[service_name]},
                    "policyTypes": ["Ingress", "Egress"],
                    "ingress": ingress,
                    "egress": egress,
                },
            }
        )
    return policies


def write_policies(policies: list[dict[str, Any]], output: str | Path | None) -> None:
    """Render deterministically to stdout or atomically replace an output file."""
    rendered = yaml.safe_dump_all(
        policies,
        explicit_start=True,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
    )
    if output is None:
        sys.stdout.write(rendered)
        return
    destination = Path(output)
    if not destination.parent.exists():
        raise IntentError(f"output directory does not exist: {destination.parent}")
    temporary_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination.parent, delete=False
        ) as temporary:
            temporary.write(rendered)
            temporary_name = temporary.name
        os.replace(temporary_name, destination)
    except OSError as error:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)
        raise IntentError(f"could not write output to {destination}: {error}") from error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="YAML network intent file")
    parser.add_argument("--output", help="output YAML file (default: stdout)")
    args = parser.parse_args(argv)
    try:
        intent = load_intent(args.input)
        write_policies(generate_policies(intent), args.output)
    except IntentError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

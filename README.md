# Code Clinic Problem 15: Kubernetes NetworkPolicy Generator

## Project overview

This Python tool converts a small YAML network-intent document into deterministic Kubernetes `NetworkPolicy` resources. It generates one policy per service selector, pairs each allowed connection with source egress and destination ingress permissions, and optionally permits DNS to explicitly selected DNS pods.

**Code-only lab:** generation, linting, schema validation, and tests are local/offline operations. No Kubernetes resources or cloud infrastructure have been deployed or changed.

## Original problem statement

> Write a Go or Python tool that generates NetworkPolicy YAML from a simple YAML intent file describing allowed ingress/egress between services.

The implementation uses Python, PyYAML, pytest, Ruff, and jsonschema. CI validates generated resources against the committed offline schema for the exact NetworkPolicy subset this tool emits; it does not contact a cluster.

## Enterprise problem

Hand-maintained policies are easy to duplicate inconsistently. This generator lets teams state intended service-to-service flows once and produces narrow, reviewable policies. Every generated policy selects only the declared pods and includes both policy directions, enabling default-deny behavior for selected pods while explicitly allowing only declared traffic and optional DNS.

## Architecture

```mermaid
flowchart LR
  I[Intent YAML] --> V[Safe YAML load and validation]
  V --> G[Deterministic policy generator]
  G --> Y[NetworkPolicy YAML]
  Y --> S[Offline Kubernetes schema validation]
  Y --> T[Tests, lint, and review]
```

## Repository layout

```text
.
├── .github/workflows/ci.yml
├── README.md
└── kubernetes-networkpolicy-generator/
    ├── generator.py
    ├── requirements.txt
    ├── examples/intent.yaml
    ├── examples/generated-networkpolicies.yaml
    └── tests/test_generator.py
```

There is one README at the repository root and one repository-level workflow.

## Prerequisites and installation

- Python 3.11 or later
- pip

From the repository root:

```bash
python -m pip install -r kubernetes-networkpolicy-generator/requirements.txt
```

## Intent format

The sample intent is in `kubernetes-networkpolicy-generator/examples/intent.yaml`:

```yaml
namespace: production
services:
  frontend:
    labels: {app: frontend}
  backend:
    labels: {app: backend}
  database:
    labels: {app: database}
connections:
  - from: frontend
    to: backend
    port: 8080
    protocol: TCP
dns:
  enabled: true
  namespace: kube-system
  labels: {k8s-app: kube-dns}
```

Each service name represents a group of Pods selected by its labels; it does not have to be the name of a Kubernetes Service resource. Service selectors must be distinct and non-overlapping. The tool rejects selectors that could match the same Pod, invalid label syntax, unknown service references, invalid ports/protocols, malformed DNS configuration, and invalid YAML. Duplicate identical connections are collapsed.

## Generation behavior

For each `from: source` to `to: destination` connection, the source policy receives an egress rule targeting the destination Pod selector, and the destination policy receives an ingress rule whose source is the source Pod selector. Connections with the same peer are grouped by port. No undeclared service-to-service path is generated.

Each policy declares both `Ingress` and `Egress`. An empty direction is emitted as `[]`, which denies that direction for selected Pods unless another applicable NetworkPolicy allows traffic. NetworkPolicies are additive: another policy can grant access beyond the rules generated here. The tool does not create a namespace-wide policy affecting unrelated Pods.

When DNS is enabled, each selected service gets TCP and UDP port 53 egress to a peer combining the configured DNS namespace selector (`kubernetes.io/metadata.name`) and DNS Pod labels. Both selectors must match. Cluster DNS labels vary; NodeLocal DNSCache or other DNS designs can require different rules.

## Generate policies

Generate the committed example file:

```bash
python kubernetes-networkpolicy-generator/generator.py \
  --input kubernetes-networkpolicy-generator/examples/intent.yaml \
  --output kubernetes-networkpolicy-generator/examples/generated-networkpolicies.yaml
```

Omit `--output` to write YAML to stdout:

```bash
python kubernetes-networkpolicy-generator/generator.py \
  --input kubernetes-networkpolicy-generator/examples/intent.yaml
```

Input is fully loaded and validated before output is replaced. File output uses an atomic replace; it never appends duplicate documents. Errors go to stderr and return exit code 1. Success returns 0. The generator never invokes `kubectl`.

The generated example allows frontend to backend on TCP 8080, backend to database on TCP 5432, and the configured DNS flows. It does not allow frontend-to-database traffic. External access to frontend is intentionally not included and requires a separately reviewed explicit ingress rule.

## Validation and tests

From the repository root:

```bash
python -m pip install -r kubernetes-networkpolicy-generator/requirements.txt
python -m ruff check kubernetes-networkpolicy-generator
python -m pytest -v kubernetes-networkpolicy-generator/tests
python kubernetes-networkpolicy-generator/generator.py \
  --input kubernetes-networkpolicy-generator/examples/intent.yaml \
  --output /tmp/generated-networkpolicies.yaml
python -m pytest -v kubernetes-networkpolicy-generator/tests
diff -u kubernetes-networkpolicy-generator/examples/generated-networkpolicies.yaml /tmp/generated-networkpolicies.yaml
```

The repository includes a compact JSON Schema for the fields emitted by this generator, and pytest validates generated YAML against it offline. This focused schema covers the generated subset, not the complete upstream Kubernetes API schema; it does not prove that a cluster's CNI enforces policies or that selectors match deployed Pods.

Tests cover policy count and namespace, selectors, paired ingress/egress flows, absence of frontend-to-database permission, default deny, DNS restrictions, invalid input, duplicate connections, deterministic output, and YAML round-tripping.

## CI

The single `.github/workflows/ci.yml` workflow runs on pull requests and pushes to `main`. It uses read-only `contents: read`, installs pinned dependencies, runs Ruff and pytest, generates output to a temporary file, validates it against the committed offline JSON Schema, and compares it with the committed generated example. It does not use cluster credentials, cloud credentials, or deployment commands.

## Security considerations

- The generator uses `yaml.safe_load()` and validates the entire intent before writing output.
- Network access is least-privilege: only declared ports, protocols, and Pod selectors are permitted; optional DNS is constrained by both namespace and Pod selectors.
- Restrict who can change intent files and generated policies. Review diffs before applying anything in a real cluster.
- Kubernetes NetworkPolicy enforcement requires a compatible CNI. Pod selectors must match actual Pod labels.
- Policies are additive, do not provide application-layer authorization, and do not encrypt traffic.
- Incorrect policies can interrupt service connectivity. Test intended flows and rollback procedures before production adoption.
- The sample omits external ingress, cluster-wide rules, named ports, IP blocks, and cross-namespace application traffic by design.
- No credentials are embedded in the sample.

## Idempotency and limitations

Identical validated input produces the same policy order, names, peer ordering, and YAML. Re-running generation replaces the specified output file atomically; it does not create Kubernetes resources. No timestamps or random identifiers are added.

This is a small single-namespace generator. It cannot discover actual workloads or CNI behavior. DNS labels differ between clusters, and a policy rendering successfully does not guarantee runtime connectivity. Generated manifests must be reviewed against workload labels, cluster DNS, CNI support, and application requirements.

## Future improvements

Potential extensions include a broader intent schema, named ports, explicit external CIDR rules, richer policy grouping, schema-version selection, and integration tests against representative CNI environments. These are outside this lab's scope.




# Problem 23: Reusable Kubernetes Centralized Logging Pipeline

This code-only lab uses Fluent Bit 4.2.3 as a Kubernetes DaemonSet to collect container logs, enrich them with Kubernetes metadata, and route them to configurable destinations. The default output is stdout. No Kubernetes resources or external logging backends have been deployed.

**Original problem:** Build a reusable Fluent Bit or Fluentd configuration that collects container logs, adds Kubernetes metadata, and routes records to Elasticsearch, S3, and Splunk.

Distributed workloads write logs on multiple nodes. A node-level collector gives operators a consistent way to collect and enrich those logs before delivering them to chosen backends.

## Architecture

```mermaid
flowchart LR
  L[Container logs on each Linux node] --> T[Fluent Bit Tail input]
  T --> K[Kubernetes metadata filter]
  K --> B[Node-local filesystem buffer]
  B --> O[stdout by default]
  B -. Optional fan-out .-> E[Elasticsearch]
  B -. Optional fan-out .-> S[S3]
  B -. Optional fan-out .-> H[Splunk HEC]
```

## Project layout

The implementation is in `kubernetes-fluentbit-logging-pipeline/`:

- `kubernetes/`: Namespace, ServiceAccount, read-only pod metadata RBAC, DaemonSet and Kustomize base.
- `kubernetes/config/`: service, Tail input, Kubernetes filter, stdout output and parser notes.
- `examples/`: synthetic logs, an illustrative enriched record, optional multi-backend configuration and placeholder Secret.
- `tests/`: offline YAML, RBAC, routing and Kustomize tests.
- The root `.github/workflows/ci.yml` runs the validation workflow.

## Collection and enrichment

Kustomize packages the configuration into a generated ConfigMap. Its hash changes when configuration changes, updating the DaemonSet pod template and triggering a rolling update. The DaemonSet selects Linux nodes, reads `/var/log` through a read-only mount, and uses a dedicated node-local directory for the Tail SQLite offset database and filesystem chunks. It excludes its own Fluent Bit container logs to prevent recursive stdout collection.

The Tail input reads `/var/log/containers/*.log`, tracks file offsets, observes rotations, skips oversized physical lines and uses Fluent Bit's built-in `docker, cri` multiline parsers. The Kubernetes filter uses the matching tag prefix to retrieve pod metadata, including pod, namespace, container, node and pod labels. It merges JSON application logs while retaining the original `log` field; unstructured messages remain readable. Pod annotations, namespace metadata and pod-controlled parser/exclusion overrides are disabled.

The example enriched record in `examples/enriched-log.example.json` is **synthetic**. Its `kubernetes` object illustrates the intended result; it was not produced by a live Kubernetes API test. CRI and Docker parsing is configured, but actual log paths vary. In particular, a Docker installation may resolve a `/var/log/containers` symlink to a target under `/var/lib/docker/containers`, outside the mounted `/var/log`; such a cluster needs a separately reviewed read-only mount for its actual log targets.

## Outputs and routing

`kubernetes/config/outputs.conf` contains only stdout. The separate `examples/outputs-multi-backend.conf` demonstrates fan-out: every `kube.*` record is routed to all three configured output sections:

- Elasticsearch uses TLS verification, environment-based HTTP authentication and a `kubernetes-logs` index prefix.
- S3 uses the built-in output plugin, gzip, a time/UUID key under `kubernetes/logs/`, upload thresholds and its own bounded local `store_dir`.
- Splunk uses TLS verification and an environment-provided HEC token.

For a future deployment, review and replace the placeholder endpoint, bucket and region environment values in the DaemonSet; provision Elasticsearch and Splunk values through the optional Secret references or an approved external secret manager; grant S3 access through a scoped workload identity or temporary credentials. Replace `kubernetes/config/outputs.conf` with a reviewed copy of the example before rendering. Do not commit real passwords, tokens or AWS keys. Remove unwanted output sections or change `Match` rules for selective routing. No external output is enabled by default.

## Buffering, security and limits

The Tail database and filesystem buffer use `/var/lib/fluent-bit` on each node, so offsets and queued chunks can survive an agent pod restart on that same node. Each external output's logical queue has a configured limit; S3 separately limits its own upload directory. Reaching a limit can discard old data. Monitor actual disk usage and reserve capacity: these are application buffer limits, not a filesystem quota. Node replacement, rotation, backend outages, retries, crashes and buffer exhaustion can cause lost or duplicated logs. Delivery is not guaranteed or exactly once.

The collector runs as root because access to node log files depends on host ownership and permissions; it drops Linux capabilities, disables privilege escalation and privileged mode, and uses a read-only root filesystem. Review whether your runtime's permissions allow a non-root alternative. It reads logs across workloads and needs careful access controls. The ClusterRole grants read-only pod `get` access for enrichment, not Secrets access. Optional backend credentials use Kubernetes Secret references; scope their access and use a secret manager. Encrypt backend connections, restrict network access, set backend retention and access policies, and avoid passwords, tokens or sensitive personal information in application logs.

The health endpoint listens on the pod network for kubelet probes; there is no public Service. Restrict pod-network access where needed. `Skip_Long_Lines` applies to physical lines; multiline records can exceed the configured buffer size. Filesystem buffering does not guarantee a hard host-disk ceiling. Monitor lag, retry rates, storage pressure and output failures in production.

## Local validation (PowerShell)

From `coding-clinic\kubernetes-fluentbit-logging-pipeline`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
ruff check .
yamllint -c .yamllint kubernetes examples/secret.example.yaml
kubectl kustomize kubernetes
python -m unittest discover -s tests -v
```

Kustomize rendering is local and requires no cluster credentials. Tests inspect rendered RBAC, mounts, resource limits, routing and sample files; they do not prove live metadata enrichment or delivery.

The GitHub Actions workflow additionally runs the pinned Fluent Bit image with no network for full configuration validation:

```bash
docker run --rm --network none \
  -v "$PWD/kubernetes/config:/fluent-bit/config:ro" \
  cr.fluentbit.io/fluent/fluent-bit:4.2.3 \
  --dry-run -c /fluent-bit/config/fluent-bit.conf
```

CI also copies the optional output example into a temporary configuration directory and validates it with placeholder environment variables and `--network none`. Its local smoke test uses only synthetic data and stdout:

```bash
cid=$(docker run -d --network none -v "$PWD/examples:/sample:ro" \
  cr.fluentbit.io/fluent/fluent-bit:4.2.3 -c /sample/smoke.conf)
sleep 8
docker logs "$cid"
docker rm -f "$cid"
```

No cloud credentials, Kubernetes connection or external backend is required by CI. CI's smoke test also checks that the output contains `Request completed`. The smoke configuration deliberately omits the Kubernetes filter and does not validate cluster metadata access.

## Idempotency and future use

Kubernetes declaratively manages the DaemonSet, so applying unchanged manifests should retain a single DaemonSet. Kustomize's generated ConfigMap name changes with its contents; the pod template reference changes and initiates a rolling update. Offset tracking reduces rereading, but retries can duplicate records. Live rollout and idempotency have not been tested.

Before using this on a cluster, verify the pinned image and plugin settings, kubelet probe behavior, node log paths, RBAC, admission policy, endpoint certificates, workload identity, DNS/egress, storage capacity and retention. Deploy only through an authorized change with rollback and monitoring.

## Validation status

Local YAML lint, Ruff, Kustomize rendering and six static tests passed. The Fluent Bit runtime configuration and smoke checks were not run locally: Docker was unavailable and a downloaded Windows archive did not match its published checksum. The unverified archive was not executed. The configured GitHub Actions runtime checks have not yet been run.

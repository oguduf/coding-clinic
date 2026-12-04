# Problem 21: Reusable Kubernetes Monitoring and Alerting Stack

This code-only lab provides a reusable Terraform module that installs the official `kube-prometheus-stack` Helm chart on an existing Kubernetes cluster. It standardizes Prometheus, Grafana, Alertmanager, Node Exporter, Kube State Metrics, dashboards and node/pod health alerts.

**Original problem:** Create a Terraform module that deploys Prometheus, Grafana and Alertmanager on EKS, AKS or GKE with dashboards and alerts for node and pod health.

The module is designed for standard Kubernetes and uses EKS as the reference environment. Compatibility with managed clusters has not been tested live. No cluster, Helm release or monitoring resources have been deployed for this lab.

## Architecture

```mermaid
flowchart LR
  TF[Terraform module] -->|one Helm release| OP[Prometheus Operator]
  K[Kubernetes workloads and nodes] --> MET[Node Exporter and Kube State Metrics]
  MET --> P[Prometheus]
  OP --> P
  P --> G[Grafana dashboards]
  P -->|alert rules| A[Alertmanager]
  A --> D[Discard receiver by default]
```

Prometheus collects metrics and evaluates alert rules. Grafana queries Prometheus and displays dashboards. Alertmanager groups, routes and deduplicates firing alerts. The default receiver has no integration and discards notifications; no external alert is sent until an operator explicitly configures a receiver.

## Project layout

- `terraform-kubernetes-monitoring-stack/modules/monitoring`: the reusable release, Helm values, seven alert rules and non-sensitive outputs.
- `terraform-kubernetes-monitoring-stack/examples/basic`: a kubeconfig-based root module for a future deployment.
- `terraform-kubernetes-monitoring-stack/tests`: offline chart rendering and `promtool` tests.
- `.github/workflows/ci.yml`: the single repository workflow for Terraform, Helm and alert validation.

The module pins Helm provider 2.17.x and defaults to chart `kube-prometheus-stack` 70.4.1. It creates one Helm release in a configurable namespace. ClusterIP services and disabled persistent storage are the defaults. The child module has no cloud provider configuration.

## Prerequisites and configuration

For local validation, install Terraform 1.6+, Helm 3, Python 3, and `promtool` 3.3.0. Terraform provider and chart downloads require internet access, but no cloud credentials or Kubernetes access. For a future deployment, provide an existing EKS, AKS, GKE or other compatible cluster, authorized Kubernetes access, and enough CPU and memory. Persistent volumes additionally need a compatible StorageClass and CSI driver.

Copy `examples/basic/terraform.tfvars.example` to `terraform.tfvars` and set the local kubeconfig path and context for future use. No credentials are embedded in the module. Configure the module directly to select `release_name`, `namespace`, `chart_version`, `prometheus_retention`, `persistence_enabled`, `storage_class_name`, the three volume sizes, and `grafana_admin_existing_secret`. Defaults are release/namespace `monitoring`, retention `7d`, and persistence off. Release names are limited to 26 characters to keep generated service names predictable.

Before a future install, create the namespace and provision the existing Grafana administrator Secret through an approved secret management process. The Secret must be in the monitoring namespace and contain `admin-user` and `admin-password` keys. The chart refers to that Secret; do not put credential values in Terraform variables, Git, command history or CI logs. The Helm release can use an existing namespace even though `create_namespace` is enabled. Terraform state should still be stored securely and access controlled.

## Dashboards and alerts

Chart 70.4.1 renders the `cluster-total`, `nodes`, `node-rsrc-use`, `k8s-resources-namespace`, `k8s-resources-pod`, `k8s-resources-workload` and `workload-total` dashboard ConfigMaps, among others. Together they cover cluster and node resource use, node filesystem metrics, namespace and pod CPU/memory, and workloads. Grafana provisions Prometheus as its datasource.

| Custom alert | Condition | Duration | Severity |
| --- | --- | --- | --- |
| ClinicNodeNotReady | Node Ready condition is false | 5m | critical |
| ClinicNodeHighCPU | Node CPU exceeds 85% | 10m | warning |
| ClinicNodeHighMemory | Node available memory indicates usage above 85% | 10m | warning |
| ClinicNodeDiskPressure | Node reports disk pressure | 5m | critical |
| ClinicPodCrashLooping | Container is in CrashLoopBackOff | 5m | critical |
| ClinicPodPending | Pod is Pending | 10m | warning |
| ClinicDeploymentReplicasUnavailable | Available replicas are fewer than desired | 10m | warning |

The chart's built-in rules remain enabled, so similar built-in alerts can also fire. Review routes and alert grouping before connecting a receiver. The custom rules depend on Node Exporter and Kube State Metrics; missing metrics can prevent an alert from firing.

## Alert routing

The default route groups by namespace and alert name, waits 30 seconds, groups changes every five minutes and repeats after four hours. Critical alerts use a one-hour repeat interval; both severities route to the local discard receiver. For production, supply a separately managed Alertmanager configuration with a real receiver and references to credentials provided by an approved Secret or external secret manager. Do not hardcode Slack webhook URLs or tokens in values or Terraform state. Restrict who can change routes and test delivery in a controlled environment.

## Local validation (PowerShell)

Run from the project directory, `coding-clinic\terraform-kubernetes-monitoring-stack`:

```powershell
python -m pip install -r requirements-dev.txt
terraform fmt -check -recursive
terraform -chdir=examples/basic init -backend=false
terraform -chdir=examples/basic validate

New-Item -ItemType Directory -Force chart-cache | Out-Null
helm pull kube-prometheus-stack --repo https://prometheus-community.github.io/helm-charts --version 70.4.1 --destination chart-cache
$env:HELM_CHART = (Resolve-Path chart-cache/kube-prometheus-stack-70.4.1.tgz).Path
helm lint $env:HELM_CHART -f modules/monitoring/values.yaml -f modules/monitoring/alert-rules.yaml
helm template monitoring $env:HELM_CHART --namespace monitoring -f modules/monitoring/values.yaml -f modules/monitoring/alert-rules.yaml
python tests/export_rules.py "$env:TEMP/clinic-rules.yaml"
promtool check rules "$env:TEMP/clinic-rules.yaml"
python -m unittest discover -s tests -v
```

The test suite renders the chart locally using the module's default values and alert rules, tests a persistence override, validates all seven rules, and runs synthetic `promtool test rules` cases for node readiness and pod crash loops. Terraform validation does not execute a plan or connect to Kubernetes. CI performs the equivalent checks with pinned Terraform 1.9.8, Helm 3.17.3 and promtool 3.3.0; its temporary rule file is `/tmp/clinic-rules.yaml`.

For future access from an authorized workstation, port-forward the internal services:

```powershell
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80
kubectl -n monitoring port-forward svc/monitoring-prometheus 9090:9090
kubectl -n monitoring port-forward svc/monitoring-alertmanager 9093:9093
```

These names use the default release and namespace. The module exports the actual service names for other supported release names. The commands above are documentation only and were not executed.

## Security, idempotency and limits

The monitoring stack needs cluster-wide read access to observe workloads. Node Exporter requires host access for node metrics. The chart is not fully namespace isolated or guaranteed to satisfy restricted Pod Security Standards. ClusterIP does not by itself restrict access from other cluster workloads; use NetworkPolicy, RBAC, TLS, SSO and controlled access paths in production. Protect monitoring data, backups and notification credentials; review resource limits and retention against actual usage. Persistence should use appropriately encrypted storage where required.

Terraform manages the desired Helm release in state, and Kubernetes controllers reconcile its resources. Stable release and namespace names avoid creating duplicates during unchanged applies. Do not treat this as proof of live idempotency: no apply has been run. Review the pinned chart's upgrade notes and Prometheus Operator CRD lifecycle before upgrades; back up important monitoring configuration and data.

EKS, AKS and GKE require an existing cluster and authorized access. Provider-managed control-plane metrics and scrape availability differ, and restrictive admission or network policies may require changes. Validate StorageClass support, alerts and dashboard data in each real environment. This lab has no external alert destination, no HA topology or live operational verification.

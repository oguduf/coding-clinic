"""Render the actual chart with the module's default values; no cluster access."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
VALUES = ROOT / "modules/monitoring/values.yaml"
RULES = ROOT / "modules/monitoring/alert-rules.yaml"
ALERTS = {"ClinicNodeNotReady", "ClinicNodeHighCPU", "ClinicNodeHighMemory", "ClinicNodeDiskPressure", "ClinicPodCrashLooping", "ClinicPodPending", "ClinicDeploymentReplicasUnavailable"}


def render(*extra, release="monitoring"):
    chart = os.environ.get("HELM_CHART", "")
    if not chart or not Path(chart).is_file():
        raise RuntimeError("HELM_CHART must point to the downloaded kube-prometheus-stack-70.4.1.tgz")
    command = ["helm", "template", release, chart, "--namespace", "monitoring", "-f", str(VALUES), "-f", str(RULES), *extra]
    result = subprocess.run(command, check=True, capture_output=True, text=True, encoding="utf-8")
    docs = [doc for doc in yaml.safe_load_all(result.stdout) if isinstance(doc, dict)]
    return [item for doc in docs for item in (doc.get("items", []) if doc.get("kind") == "List" else [doc])]


class MonitoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for binary in ("helm", "promtool"):
            if not shutil.which(binary):
                raise RuntimeError(f"Required test tool missing: {binary}")
        cls.docs = render()

    def test_components_and_private_services(self):
        kinds = {(doc.get("kind"), doc.get("metadata", {}).get("name")) for doc in self.docs}
        self.assertIn(("Prometheus", "monitoring-prometheus"), kinds)
        self.assertIn(("Alertmanager", "monitoring-alertmanager"), kinds)
        self.assertIn(("Deployment", "monitoring-grafana"), kinds)
        self.assertIn(("DaemonSet", "monitoring-prometheus-node-exporter"), kinds)
        self.assertIn(("Deployment", "monitoring-kube-state-metrics"), kinds)
        services = [doc for doc in self.docs if doc.get("kind") == "Service"]
        self.assertTrue(services)
        self.assertTrue(all(doc["spec"].get("type", "ClusterIP") == "ClusterIP" for doc in services))

    def test_custom_release_service_names(self):
        for release in ("xyz", "grafana-test"):
            docs = render("--set", f"fullnameOverride={release}", release=release)
            services = {d["metadata"]["name"] for d in docs if d.get("kind") == "Service"}
            self.assertIn(f"{release}-prometheus", services)
            self.assertIn(f"{release}-alertmanager", services)
            self.assertIn(release if "grafana" in release else f"{release}-grafana", services)
    def test_grafana_dashboards_datasource_and_secret(self):
        cms = [doc for doc in self.docs if doc.get("kind") == "ConfigMap"]
        self.assertGreater(sum(1 for d in cms if d.get("metadata", {}).get("labels", {}).get("grafana_dashboard") == "1"), 3)
        self.assertTrue(any("datasource" in str(d.get("data", {})).lower() and "prometheus" in str(d.get("data", {})).lower() for d in cms))
        deployment = next(d for d in self.docs if d.get("kind") == "Deployment" and d["metadata"]["name"] == "monitoring-grafana")
        env = deployment["spec"]["template"]["spec"]["containers"][-1].get("env", [])
        refs = [item.get("valueFrom", {}).get("secretKeyRef", {}) for item in env]
        self.assertTrue(any(ref.get("name") == "grafana-admin" for ref in refs))

    def test_alert_rules_and_promtool(self):
        rules = [r for doc in self.docs if doc.get("kind") == "PrometheusRule" for group in doc.get("spec", {}).get("groups", []) for r in group.get("rules", []) if str(r.get("alert", "")).startswith("Clinic")]
        self.assertEqual({r["alert"] for r in rules}, ALERTS)
        self.assertEqual(len(rules), len(ALERTS))
        for rule in rules:
            for key in ("expr", "for", "labels", "annotations"): self.assertTrue(rule.get(key))
            self.assertIn(rule["labels"].get("severity"), ("warning", "critical"))
            self.assertTrue(rule["annotations"].get("summary") and rule["annotations"].get("description"))
        original = yaml.safe_load(RULES.read_text(encoding="utf-8"))["additionalPrometheusRulesMap"]["clinic"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rules.yaml"
            path.write_text(yaml.safe_dump({"groups": original["groups"]}), encoding="utf-8")
            subprocess.run(["promtool", "check", "rules", str(path)], check=True, capture_output=True, text=True)

    def test_promtool_alert_behaviour(self):
        original = yaml.safe_load(RULES.read_text(encoding="utf-8"))["additionalPrometheusRulesMap"]["clinic"]
        case = {
            "rule_files": ["rules.yaml"], "evaluation_interval": "1m",
            "tests": [{"interval": "1m", "input_series": [
                {"series": 'kube_node_status_condition{node="test-node",condition="Ready",status="true"}', "values": "0x10"},
                {"series": 'kube_pod_container_status_waiting_reason{container="api",namespace="demo",reason="CrashLoopBackOff"}', "values": "1x10"},
            ], "alert_rule_test": [
                {"eval_time": "6m", "alertname": "ClinicNodeNotReady", "exp_alerts": [{
                    "exp_labels": {"node": "test-node", "condition": "Ready", "status": "true", "severity": "critical"},
                    "exp_annotations": {"summary": "Node is not Ready", "description": "Node test-node has not been Ready for five minutes."}}]},
                {"eval_time": "6m", "alertname": "ClinicPodCrashLooping", "exp_alerts": [{
                    "exp_labels": {"container": "api", "namespace": "demo", "reason": "CrashLoopBackOff", "severity": "critical"},
                    "exp_annotations": {"summary": "Container is crash looping", "description": "Container api in demo is crash looping."}}]},
            ]}]
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "rules.yaml").write_text(yaml.safe_dump({"groups": original["groups"]}), encoding="utf-8")
            (root / "cases.yaml").write_text(yaml.safe_dump(case), encoding="utf-8")
            subprocess.run(["promtool", "test", "rules", str(root / "cases.yaml")], check=True, capture_output=True, text=True)
    def test_default_persistence_disabled_and_no_notifications(self):
        prometheus = next(d for d in self.docs if d.get("kind") == "Prometheus")
        alertmanager = next(d for d in self.docs if d.get("kind") == "Alertmanager")
        self.assertNotIn("storage", prometheus.get("spec", {}))
        self.assertNotIn("storage", alertmanager.get("spec", {}))
        self.assertFalse(any(d.get("kind") == "PersistentVolumeClaim" for d in self.docs))
        config = yaml.safe_load(VALUES.read_text())["alertmanager"]["config"]
        self.assertEqual(config["receivers"], [{"name": "discard"}])

    def test_persistence_overrides_render_storage(self):
        docs = render("--set", "grafana.persistence.enabled=true", "--set", "grafana.persistence.size=5Gi", "--set", "prometheus.prometheusSpec.storageSpec.volumeClaimTemplate.spec.accessModes[0]=ReadWriteOnce", "--set", "prometheus.prometheusSpec.storageSpec.volumeClaimTemplate.spec.resources.requests.storage=10Gi", "--set", "alertmanager.alertmanagerSpec.storage.volumeClaimTemplate.spec.accessModes[0]=ReadWriteOnce", "--set", "alertmanager.alertmanagerSpec.storage.volumeClaimTemplate.spec.resources.requests.storage=2Gi")
        prom = next(d for d in docs if d.get("kind") == "Prometheus")
        alert = next(d for d in docs if d.get("kind") == "Alertmanager")
        self.assertEqual(prom["spec"]["storage"]["volumeClaimTemplate"]["spec"]["resources"]["requests"]["storage"], "10Gi")
        self.assertEqual(alert["spec"]["storage"]["volumeClaimTemplate"]["spec"]["resources"]["requests"]["storage"], "2Gi")
        self.assertTrue(any(d.get("kind") == "PersistentVolumeClaim" and d["metadata"]["name"] == "monitoring-grafana" for d in docs))

if __name__ == "__main__": unittest.main()

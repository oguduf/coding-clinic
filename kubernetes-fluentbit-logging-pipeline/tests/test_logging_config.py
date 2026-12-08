"""Static checks and Kustomize rendering; no Kubernetes API access."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
K8S = ROOT / "kubernetes"


def load(path):
    return list(yaml.safe_load_all(path.read_text(encoding="utf-8")))


def blocks(path):
    text = path.read_text(encoding="utf-8")
    return [part for part in re.split(r"(?m)^\s*\[(?:OUTPUT|INPUT|FILTER)\]\s*$", text, flags=re.I) if part.strip() and not part.strip().startswith("#")]


class LoggingConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("kubectl"):
            raise RuntimeError("kubectl is required for offline Kustomize rendering")
        result = subprocess.run(["kubectl", "kustomize", str(K8S)], capture_output=True, text=True, check=True, encoding="utf-8")
        cls.resources = [doc for doc in yaml.safe_load_all(result.stdout) if isinstance(doc, dict)]
        cls.ds = next(doc for doc in cls.resources if doc.get("kind") == "DaemonSet")
        cls.pod = cls.ds["spec"]["template"]["spec"]
        cls.container = cls.pod["containers"][0]
        cls.config = next(doc for doc in cls.resources if doc.get("kind") == "ConfigMap")

    def test_yaml_and_namespace(self):
        for path in K8S.glob("*.yaml"):
            self.assertTrue(all(isinstance(doc, dict) for doc in load(path)))
        self.assertEqual(self.ds["metadata"]["namespace"], "logging")
        self.assertEqual(self.pod["nodeSelector"]["kubernetes.io/os"], "linux")

    def test_service_account_and_rbac(self):
        self.assertEqual(self.pod["serviceAccountName"], "fluent-bit")
        role = next(d for d in self.resources if d.get("kind") == "ClusterRole")
        self.assertEqual(set(role["rules"][0]["resources"]), {"pods"})
        self.assertEqual(set(role["rules"][0]["verbs"]), {"get"})
        binding = next(d for d in self.resources if d.get("kind") == "ClusterRoleBinding")
        self.assertEqual(binding["subjects"][0]["name"], "fluent-bit")
        self.assertEqual(binding["subjects"][0]["namespace"], "logging")
        self.assertEqual(binding["roleRef"]["name"], role["metadata"]["name"])

    def test_daemonset_safety_and_rollout(self):
        self.assertEqual(self.container["image"], "cr.fluentbit.io/fluent/fluent-bit:4.2.3")
        self.assertFalse(self.container["securityContext"]["privileged"])
        self.assertFalse(self.container["securityContext"]["allowPrivilegeEscalation"])
        self.assertTrue(self.container["securityContext"]["readOnlyRootFilesystem"])
        self.assertIn("cpu", self.container["resources"]["limits"])
        self.assertIn("memory", self.container["resources"]["limits"])
        mounts = {m["name"]: m for m in self.container["volumeMounts"]}
        self.assertTrue(mounts["varlog"]["readOnly"])
        self.assertNotEqual(mounts["state"].get("readOnly"), True)
        self.assertEqual(mounts["config"]["name"], "config")
        config_vol = next(v for v in self.pod["volumes"] if v["name"] == "config")
        self.assertEqual(config_vol["configMap"]["name"], self.config["metadata"]["name"])
        self.assertTrue(self.config["metadata"]["name"].startswith("fluent-bit-config-"))
        self.assertEqual(self.ds["spec"]["updateStrategy"]["type"], "RollingUpdate")
        self.assertFalse(any(d.get("kind") == "Service" for d in self.resources))

    def test_input_filter_and_default_stdout(self):
        conf = self.config["data"]
        input_conf = conf["inputs.conf"].lower()
        filter_conf = conf["filters.conf"].lower()
        self.assertIn("/var/log/containers/*.log", input_conf)
        self.assertIn("multiline.parser      docker, cri", input_conf)
        self.assertIn("exclude_path", input_conf)
        self.assertIn("storage.type          filesystem", input_conf)
        self.assertIn("/var/lib/fluent-bit/tail.db", input_conf)
        self.assertIn("kube_tag_prefix       kube.var.log.containers.", filter_conf)
        self.assertIn("k8s-logging.exclude   off", filter_conf)
        output = blocks(K8S / "config/outputs.conf")
        self.assertEqual(len(output), 1)
        self.assertRegex(output[0].lower(), r"name\s+stdout")
        self.assertIn("storage.total_limit_size", output[0].lower())

    def test_fanout_encryption_and_secret_references(self):
        output = (ROOT / "examples/outputs-multi-backend.conf").read_text(encoding="utf-8")
        sections = re.findall(r"(?ms)^\[OUTPUT\]\s*\n(.*?)(?=^\[OUTPUT\]|\Z)", output)
        self.assertEqual(len(sections), 3)
        for section, name in zip(sections, ("es", "s3", "splunk")):
            self.assertRegex(section.lower(), rf"name\s+{name}\b")
            self.assertRegex(section.lower(), r"match\s+kube\.\*")
        self.assertEqual(output.lower().count("tls.verify                on"), 2)
        self.assertIn("${ES_PASSWORD}", output)
        self.assertIn("${SPLUNK_HEC_TOKEN}", output)
        self.assertIn("store_dir_limit_size", output)
        secret = load(ROOT / "examples/secret.example.yaml")[0]
        self.assertTrue(all(value.startswith("<replace-") for value in secret["stringData"].values()))
        refs = [e["valueFrom"]["secretKeyRef"] for e in self.container["env"] if "valueFrom" in e]
        self.assertTrue(all(ref.get("optional") is True for ref in refs))

    def test_synthetic_example(self):
        sample = json.loads((ROOT / "examples/enriched-log.example.json").read_text(encoding="utf-8"))
        self.assertTrue(sample["synthetic_example"])
        self.assertIn("namespace_name", sample["kubernetes"])

if __name__ == "__main__":
    unittest.main()

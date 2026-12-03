import json
import unittest
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]


def template_environment():
    env = Environment(loader=FileSystemLoader(ROOT / "templates"))
    env.filters["from_json"] = json.loads
    env.filters["to_json"] = json.dumps
    env.filters["to_nice_json"] = lambda value: json.dumps(value, indent=2)
    env.filters["bool"] = lambda value: str(value).lower() in {"true", "yes", "1", "on"}
    env.globals["lookup"] = lambda _plugin, _path, **_kwargs: ""
    return env


class RotationTests(unittest.TestCase):
    def test_yaml_documents_parse(self):
        for path in ROOT.rglob("*.yml"):
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertIsNotNone(yaml.safe_load(path.read_text(encoding="utf-8")))

    def test_inventory_uses_documentation_addresses(self):
        data = yaml.safe_load((ROOT / "inventory/hosts.yml").read_text(encoding="utf-8"))
        hosts = data["all"]["children"]["linux_servers"]["hosts"]
        self.assertEqual(set(hosts), {"web-01", "app-01"})
        self.assertTrue(all(h["ansible_host"].startswith("192.0.2.") for h in hosts.values()))

    def test_safe_defaults_and_serial_local_mode(self):
        defaults = yaml.safe_load((ROOT / "inventory/group_vars/all.yml").read_text(encoding="utf-8"))
        self.assertFalse(defaults["ssh_rotation_enabled"])
        self.assertTrue(defaults["ssh_rotation_dry_run"])
        plays = yaml.safe_load((ROOT / "rotate-ssh.yml").read_text(encoding="utf-8"))
        self.assertFalse(plays[0]["gather_facts"])
        self.assertEqual(plays[0]["connection"], "local")
        self.assertEqual(plays[1]["serial"], 1)
        self.assertIn("else 'local'", plays[1]["vars"]["ansible_connection"])

    def test_backup_add_validate_retire_order_and_rollback(self):
        tasks = ROOT / "roles/ssh_rotation/tasks"
        main = (tasks / "main.yml").read_text(encoding="utf-8")
        self.assertLess(main.index("backup.yml"), main.index("stage_host_keys.yml"))
        self.assertLess(main.index("add_authorized_keys.yml"), main.index("retire_authorized_keys.yml"))
        self.assertIn("rollback.yml", main)
        add = (tasks / "add_authorized_keys.yml").read_text(encoding="utf-8")
        self.assertIn("exclusive: false", add)
        access = (tasks / "validate_access.yml").read_text(encoding="utf-8")
        self.assertIn("StrictHostKeyChecking=yes", access)
        self.assertNotIn("StrictHostKeyChecking=no", access)

    def test_rotation_id_is_bound_to_config(self):
        precheck = (ROOT / "roles/ssh_rotation/tasks/precheck.yml").read_text(encoding="utf-8")
        self.assertIn("config_digest", precheck)
        self.assertIn("Choose a new rotation ID", precheck)

    def test_inventory_template_renders_json_and_simulated_status(self):
        env = template_environment()
        output = env.get_template("key-inventory.json.j2").render(
            ssh_rotation_controller_report_dir="reports", ssh_rotation_enabled=False,
            ssh_rotation_dry_run=True, ssh_rotation_id="test-001",
            groups={"linux_servers": ["web-01"]},
            hostvars={"web-01": {"inventory_hostname": "web-01", "server_owner": "owner@example.com"}},
        )
        data = json.loads(output)
        self.assertEqual(data["servers"][0]["status"], "simulated")
        self.assertNotIn("private_key", output.lower())

    def test_notification_is_local_and_displays_status(self):
        env = template_environment()
        output = env.get_template("notification.txt.j2").render(
            report_hostname="web-01", report_owner="owner@example.com", ssh_rotation_id="test-001",
            report_fingerprints=[], report_status="simulated", report_detail="offline",
        )
        self.assertIn("SIMULATED", output)
        self.assertIn("no email was sent", output)


if __name__ == "__main__":
    unittest.main()
"""Run scanner and isolated Git hook integration checks with synthetic data."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / ".gitleaks.toml"
HOOK = ROOT / ".pre-commit-config.yaml"


def run(*args, cwd=None):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


class ScanningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for command in ("git", "gitleaks", "pre-commit"):
            if not shutil.which(command):
                raise RuntimeError(f"Required executable is unavailable: {command}")

    def scan(self, name, contents):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, name).write_text(contents, encoding="utf-8")
            return run("gitleaks", "dir", directory, "--config", str(CONFIG),
                       "--redact", "--exit-code", "1")

    def test_clean_app(self):
        self.assertEqual(self.scan("app.py", 'import os\nkey = os.getenv("APP_API_KEY")\n').returncode, 0)

    def test_clean_terraform(self):
        self.assertEqual(self.scan("main.tf", 'variable "password" { sensitive = true }\n').returncode, 0)

    def test_custom_token_detected(self):
        token = "ENT" + "LAB_" + "abcdEFGH01234567" * 2
        self.assertEqual(self.scan("app.py", f'key = "{token}"\n').returncode, 1)

    def test_infrastructure_credential_detected(self):
        token = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
        self.assertEqual(self.scan("main.tf", f'access_key = "{token}"\n').returncode, 1)

    def test_environment_references(self):
        self.assertEqual(self.scan("config.yaml", 'api_key_env: APP_API_KEY\n').returncode, 0)

    def test_commit_blocked_then_clean_commit_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            for command in (("git", "init"), ("git", "config", "user.name", "Example Developer"),
                            ("git", "config", "user.email", "developer@example.invalid")):
                result = run(*command, cwd=directory)
                self.assertEqual(result.returncode, 0, result.stderr)
            shutil.copy(CONFIG, Path(directory, CONFIG.name))
            shutil.copy(HOOK, Path(directory, HOOK.name))
            result = run("pre-commit", "install", "--install-hooks", cwd=directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            token = "ENT" + "LAB_" + "abcdEFGH01234567" * 2
            path = Path(directory, "app.py")
            path.write_text(f'key = "{token}"\n', encoding="utf-8")
            self.assertEqual(run("git", "add", ".", cwd=directory).returncode, 0)
            blocked = run("git", "commit", "-m", "blocked", cwd=directory)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("Failed", blocked.stdout + blocked.stderr)
            path.write_text('import os\nkey = os.getenv("APP_API_KEY")\n', encoding="utf-8")
            self.assertEqual(run("git", "add", ".", cwd=directory).returncode, 0)
            clean = run("git", "commit", "-m", "clean", cwd=directory)
            self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)


if __name__ == "__main__":
    unittest.main()
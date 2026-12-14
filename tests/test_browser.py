import base64
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from broker import approvals, engine, fixtures
from sandbox import workspace, project


class BrowserTests(unittest.TestCase):
    def test_exact_registry(self):
        image = "mcr.microsoft.com/playwright:v1.64.1-noble"
        self.assertEqual(approvals.reference(image), image)
        for ref in [
            image.replace("playwright", "other"),
            image.replace("64", "65"),
            image + ".other",
        ]:
            with self.assertRaises(ValueError):
                approvals.reference(ref)

    def test_cache_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / ".cache").symlink_to(home)
            with self.assertRaises(ValueError):
                workspace.cache_roots(home)

    def test_fixture(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(approvals, "ROOT", Path(temp)):
            data = b"fixture" * 120000
            key = hashlib.sha256(data).hexdigest()
            fixtures.put({"sha256": key, "data": base64.b64encode(data).decode()})
            raw = data * 7
            ref = {"chunks": [key] * 7, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            with self.assertRaises(ValueError):
                fixtures.read(ref)
            raw = b"a" * (6 * fixtures.CHUNK)
            key = hashlib.sha256(raw[: fixtures.CHUNK]).hexdigest()
            fixtures.put({"sha256": key, "data": base64.b64encode(raw[: fixtures.CHUNK]).decode()})
            ref = {"chunks": [key] * 6, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            snapshot = {"directory": False, "files": {"data.json": ref}}
            self.assertEqual(engine.files(snapshot, fixture=True), snapshot["files"])
            with self.assertRaises(ValueError):
                engine.files(snapshot)
            ref["sha256"] = "0" * 64
            with self.assertRaises(ValueError):
                fixtures.read(ref)
            for name in [
                ".git/config",
                ".npmrc",
                "a/id_rsa",
                "data.keyring",
                "target/app",
                "node_modules/demo",
                "secret.pem",
                ".env",
            ]:
                self.assertFalse(fixtures.safe(name))
                self.assertFalse(project.safe(name))

    def test_approval_workflow(self):
        text = Path("sandbox/sandbox-toolchains/SKILL.md").read_text()
        for phrase in (
            "Approval required: <ID>",
            "all approved",
            "once to regenerate",
            "Never approve your own",
            "actual service readiness",
        ):
            self.assertIn(phrase, text)

    def test_browser_pinning(self):
        dockerfile = Path("sandbox/Dockerfile").read_text()
        self.assertIn("PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright", dockerfile)
        script = Path("sandbox/playwright.sh").read_text()
        for version in ("1.64.1", "1248", "156.0.8078.4", "1013", "--with-deps"):
            self.assertIn(version, script)
        worker = Path("vm/worker.cjs").read_text()
        self.assertIn("chromiumSandbox: true", worker)
        service = Path("vm/worker-init.sh").read_text()
        for option in (
            "PrivateNetwork=yes",
            "ProtectHome=yes",
            "NoNewPrivileges=yes",
            "CapabilityBoundingSet=\n",
        ):
            self.assertIn(option, service)

    def test_hosts(self):
        hosts = Path("config/domains.txt").read_text().splitlines()
        for domain in (
            "cdn.playwright.dev",
            "storage.googleapis.com",
            "archive.ubuntu.com",
            "security.ubuntu.com",
            "registry.npmjs.org",
            "repo.maven.apache.org",
        ):
            self.assertIn(domain, hosts)
            self.assertNotIn("*." + domain, hosts)

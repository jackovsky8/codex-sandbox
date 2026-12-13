import base64
import io
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from broker import policy
from scripts import catalog, images
from vm import first_boot, seed

CACHE = {"image": "redis:7-bookworm", "port": 6379, "memory": "256m", "autostart": True}
REF = "redis@sha256:" + "a" * 64


class CatalogTests(unittest.TestCase):
    def test_review(self):
        spec = CACHE | {"environment": {"TOKEN": "hidden"}, "command": ["run", ""]}
        data = policy.snapshot({"cache": spec}, {"cache": REF})
        with patch("sys.stderr", new_callable=io.StringIO) as output:
            catalog.review(data)
        review = output.getvalue()
        self.assertIn("[1/1] cache", review)
        self.assertIn("a" * 64, review)
        self.assertIn(hashlib.sha256(catalog.encode(data)).hexdigest(), review)
        self.assertIn('["run", ""]', review)
        self.assertIn("TOKEN", review)
        self.assertNotIn("hidden", review)
        self.assertTrue(all(len(line) <= 80 for line in review.splitlines()))

    def test_strict_schema(self):
        for key, value in [
            ("privileged", True),
            ("mounts", []),
            ("network_mode", "host"),
            ("port", True),
            ("user", "0:0"),
            ("memory", "0m"),
            ("autostart", "yes"),
            ("command", "run"),
            ("environment", {"TEST": 1}),
            ("image", "--help"),
            ("ports", {}),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                policy.validate({"cache": CACHE | {key: value}})
        for name in ("proxy", "codex", "broker", "a/../../", "bad.name", "-flag", "localhost"):
            with self.assertRaises(ValueError):
                policy.validate({name: CACHE})
        for ref in ("redis:latest", "other@sha256:" + "a" * 64, "redis@sha256:abcd"):
            with self.assertRaises(ValueError):
                policy.snapshot({"cache": CACHE}, {"cache": ref})

    def test_seed_freezes_custom_policy(self):
        base = catalog.defaults()
        pins = {k: v for k, v in json.loads(first_boot.LOCK.read_text()).items() if k in base}
        with (
            patch.object(first_boot, "LOCK") as frozen,
            patch.object(catalog, "LOCAL", Path("config/services.example.yaml")),
            patch.object(catalog, "resolve", return_value=REF),
        ):
            frozen.read_bytes.return_value = catalog.encode(pins)
            selected = first_boot.locked_policy(True)
            rendered = seed.render("!", policy=selected)
        encoded = rendered.split("content: '", 1)[1].split("'", 1)[0]
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(encoded))) as archive:
            pins = json.load(archive.extractfile("vm/images.json"))
            local = json.load(archive.extractfile("config/services.local.yaml"))
            self.assertEqual(pins["cache-test"], REF)
            self.assertNotIn("autostart", local["services"]["cache-test"])
            self.assertNotIn("config/approved.json", archive.getnames())
            with tempfile.TemporaryDirectory() as work:
                archive.extractall(work, filter="data")
                actual = subprocess.check_output(
                    ["python3", "vm/first_boot.py", "digest"], cwd=work, text=True
                ).strip()
                self.assertEqual(actual, hashlib.sha256(catalog.encode(selected)).hexdigest())
                self.assertIn("VM_IMAGE_APPROVAL=" + actual, rendered)
                second = subprocess.check_output(
                    ["python3", "vm/seed.py", "--initial-archive"], cwd=work
                )
                with tarfile.open(fileobj=io.BytesIO(second)) as deployment:
                    self.assertIn("config/services.local.yaml", deployment.getnames())

    def test_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "local.yaml"
            path.write_text("services:\n  cache: 1\n  cache: 2\n")
            with self.assertRaises(ValueError):
                catalog.read_yaml(path)

    def test_stage_and_approve(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            paths = {
                "APPROVED": folder / "approved.json",
                "PENDING": folder / "candidates.json",
                "LOCAL": folder / "local.yaml",
            }
            base = policy.snapshot(
                catalog.defaults(),
                {
                    name: ref
                    for name, ref in json.loads(first_boot.LOCK.read_bytes()).items()
                    if name in catalog.defaults()
                },
            )
            catalog.save(paths["APPROVED"], base)
            with (
                patch.multiple(catalog, **paths),
                patch.multiple(images, **paths),
                patch.object(images, "wizard", return_value=("cache-test", CACHE)),
                patch.object(catalog, "resolve", return_value=REF),
                patch.object(images, "review"),
                patch.object(subprocess, "run") as run,
                patch.object(subprocess, "check_output", return_value=""),
                patch("builtins.input", side_effect=["cancel", "APPROVE", "APPROVE"]),
            ):
                images.stage("image-add", None)
                with self.assertRaises(SystemExit):
                    images.apply()
                run.assert_not_called()
                self.assertEqual(catalog.active(), base)
                images.apply()
                self.assertEqual(catalog.active()["images"]["cache-test"], REF)
                images.stage("image-remove", "cache-test")
                images.apply()
                self.assertEqual(catalog.active(), base)
                self.assertEqual(catalog.desired(), base["services"])

    def test_preserve_other_digests(self):
        base = policy.snapshot({"cache": CACHE}, {"cache": REF})
        with patch.object(catalog, "resolve", return_value=REF) as lookup:
            catalog.candidate({"cache": CACHE, "cache-2": CACHE}, base)
            lookup.assert_called_once_with(CACHE["image"])

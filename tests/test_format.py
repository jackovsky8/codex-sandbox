from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import format as formatter


class FormatTests(unittest.TestCase):
    def test_artifacts_excluded(self):
        for name in (
            ".env",
            "vm/config.env",
            "config/candidates.json",
            "config/approved.json",
            ".vm/example/user-data",
            ".docker-local/config.json",
            "secrets/tokens.json",
            "config/domains.local.txt",
            "keys.pem",
            "vm/disk.vdi",
        ):
            self.assertIsNone(formatter.kind(Path(name)), name)

    def test_policy(self):
        for name, kind in (
            ("sandbox/servicectl", "python"),
            ("Makefile", "make"),
            (".env.example", "text"),
            ("vm/config.example.env", "text"),
            ("vm/modules/firewall.sh", "shell"),
            ("new.xyz", "unknown"),
        ):
            self.assertEqual(formatter.kind(Path(name)), kind)

    def test_exclude_links_and_binary(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "run.sh"
            file.write_bytes(b"one\0two")
            link = Path(folder) / "linked.sh"
            link.symlink_to(file)
            with patch.object(formatter, "sources", return_value=[file, link]):
                self.assertEqual(formatter.snapshot(), {})
                file.write_bytes(b"echo test\n")
                self.assertEqual(list(formatter.snapshot()), [str(file)])

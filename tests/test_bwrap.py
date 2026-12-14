import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


class BubblewrapTests(unittest.TestCase):
    def test_exact_rules_and_scope(self):
        opt = yaml.safe_load(Path("compose.bwrap.yaml").read_text())
        self.assertEqual(list(opt["services"]), ["codex"])
        self.assertEqual(
            opt["services"]["codex"]["security_opt"],
            ["no-new-privileges:true", "seccomp=./.bwrap-profile"],
        )
        rules = json.loads(Path("tools/bwrap/extra-rules.json").read_text())
        expected = [("clone", 0, 0x38020011), ("unshare", 0, 0x10000000), ("umount2", 1, 2)]
        expected += [
            ("mount", 3, f)
            for f in (
                0x8C000,
                6,
                0xC0EDD000,
                0xD000,
                0x4C000,
                10,
                0x9027,
                0x209027,
                0x20902F,
                0x209026,
            )
        ]
        self.assertCountEqual(
            rules,
            [{"names": ["pivot_root"], "action": "SCMP_ACT_ALLOW"}]
            + [
                {
                    "names": [name],
                    "action": "SCMP_ACT_ALLOW",
                    "args": [{"index": index, "op": "SCMP_CMP_EQ", "value": flag}],
                }
                for name, index, flag in expected
            ],
        )

    def test_managed_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Makefile").write_text(
                Path("Makefile").read_text() + "\nshow-files:\n\t@echo $(COMPOSE_FILE)\n"
            )

            def files():
                return subprocess.check_output(
                    ["make", "--no-print-directory", "show-files"], cwd=root, text=True
                ).strip()

            self.assertEqual(files(), "compose.yaml")
            (root / ".bwrap-profile").touch()
            self.assertEqual(files(), "compose.yaml:compose.bwrap.yaml")
            (root / ".remote-enabled").touch()
            self.assertEqual(files(), "compose.yaml:compose.remote.yaml:compose.bwrap.yaml")

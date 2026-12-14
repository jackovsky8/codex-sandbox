import io
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from sandbox import workspace as ws


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / "workspace"
        self.root.mkdir()
        self.cfg = base / ".codex"
        self.cfg.mkdir()
        self.enterContext(
            patch.multiple(ws, ROOT=self.root, CONFIG=self.cfg, TEMPLATE=Path("sandbox/AGENTS.md"))
        )

    def checkout(self, name):
        folder = self.root / name
        subprocess.run(["git", "init", "-q", str(folder)], check=True)
        return folder

    def test_selection(self):
        self.assertEqual(ws.selected(ws.checkouts()), self.root)
        first = self.checkout("one")
        (self.root / "alias").symlink_to(first)
        (self.root / "fake" / ".git").mkdir(parents=True)
        self.assertEqual(ws.selected(ws.checkouts()), first)
        other = self.checkout("two")
        self.assertEqual(ws.selected(ws.checkouts()), self.root)
        for value in ("../one", "alias", "fake", "missing", "/workspace/one", "one;id"):
            with patch("sys.stdin", io.StringIO(value)), self.assertRaises(SystemExit):
                ws.main(["select"])
        with patch("sys.stdin", io.StringIO("two\n")):
            ws.main(["select"])
        self.assertEqual(ws.selected(ws.checkouts()), other)
        other.rename(self.cfg / "moved")
        self.assertEqual(ws.selected(ws.checkouts()), self.root)

    def test_migration(self):
        cfg = self.cfg / "config.toml"
        cfg.write_text(
            'sandbox_mode = "workspace-write"\n[sandbox_workspace_write]\nnetwork_access = true\n[other]\nkey = 42\n'
        )
        ws.configure()
        before = cfg.read_text()
        ws.configure()
        self.assertEqual(cfg.read_text(), before)
        parsed = tomllib.loads(before)
        self.assertEqual(
            parsed["sandbox_workspace_write"]["writable_roots"], ws.cache_roots(self.cfg.parent)
        )
        self.assertEqual(parsed["other"]["key"], 42)
        self.assertEqual(parsed["sandbox_mode"], "workspace-write")
        agents = self.cfg / "AGENTS.md"
        agents.write_text("Personal instructions")
        ws.instructions(self.root / "one")
        ws.instructions(self.root / "two")
        self.assertIn("Personal instructions", agents.read_text())
        self.assertIn(str(self.root / "two"), agents.read_text())
        self.assertNotIn(str(self.root / "one"), agents.read_text())
        self.assertEqual(agents.read_text().count(ws.BEGIN), 1)

    def test_preserve_local_settings(self):
        cfg = self.cfg / "config.toml"
        raw = '[sandbox_workspace_write]\nwritable_roots = ["/workspace", "/tmp"]\n'
        cfg.write_text(raw)
        ws.configure()
        self.assertEqual(cfg.read_text(), raw)
        (self.cfg / "AGENTS.md").symlink_to(cfg)
        with self.assertRaises(ValueError):
            ws.instructions(self.root)
        self.assertEqual(cfg.read_text(), raw)

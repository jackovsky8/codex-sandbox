import base64
import contextlib
import curses
import importlib.util
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from broker import approvals, engine
from proxy import network
from sandbox import project
from scripts import vm_auth as credentials, review
from vm import seed


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for obj, name, value in [
            (approvals, "ROOT", self.root),
            (network, "DATABASE", self.root / "net.db"),
        ]:
            p = patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_group(self):
        def submit(arg, source=b"abc"):
            body = engine.probe_policy(
                "sample",
                dict(
                    service="web",
                    image="php:8",
                    entrypoint="php",
                    command=["-n", "/src/test.php", arg],
                    target="/src",
                    snapshot={
                        "directory": True,
                        "files": {"test.php": base64.b64encode(source).decode()},
                    },
                ),
            )
            with approvals.journal() as db:
                return approvals.submit(db, body)

        client = MagicMock()
        client.api.inspect_distribution.return_value = {
            "Descriptor": {"digest": "sha256:" + "a" * 64}
        }

        def call(action, **kw):
            return approvals.review(client, dict(action=action, **kw))

        self.assertEqual(submit("one"), submit("one"))
        submit("two")
        (row,) = call("list")
        item = call("review", id=row["id"])
        self.assertEqual(len(item["details"]["arguments"]), 2)
        submit("three")
        with self.assertRaises(ValueError):
            call("approve", id=row["id"], version=item["version"])
        (row,) = call("list")
        item = call("review", id=row["id"])
        call("approve", id=item["id"], version=item["version"])
        for arg in ("one", "two", "three"):
            self.assertEqual(submit(arg)[1], "approved")
        self.assertEqual(submit("new")[1], "pending")
        self.assertEqual(submit("one", b"edited")[1], "pending")
        self.assertEqual(len([x for x in call("list") if x["status"] == "pending"]), 2)

    def test_run_output(self):
        for result, exitcode in [
            ({"stdout": "result", "stderr": "diagnostic", "exit": 17}, 17),
            ({}, None),
        ]:
            answer = MagicMock()
            answer.__enter__.return_value = io.StringIO(json.dumps(result))
            out, err = io.StringIO(), io.StringIO()
            with (
                patch.object(project, "probe", return_value={}),
                patch.object(subprocess, "check_output", return_value=b'{"name":"demo"}'),
                patch.object(project.urllib.request, "urlopen", return_value=answer),
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit) as exc,
            ):
                project.main(["compose", "run"])
            if exitcode:
                self.assertEqual(
                    (out.getvalue(), err.getvalue(), exc.exception.code),
                    ("result", "diagnostic", 17),
                )
            else:
                self.assertIn("Invalid broker", str(exc.exception))

    @unittest.skipUnless(importlib.util.find_spec("tldextract"), "Requires tldextract")
    def test_network(self):
        for host in ("a.example.co.uk", "example.co.uk", "a.example.co.uk", "b.example.co.uk"):
            self.assertIsNone(network.access(host))
        rows = network.handle({"action": "list"})
        self.assertEqual(len(rows), 1)
        item = rows[0]
        self.assertEqual(item["id"], "example.co.uk")
        self.assertEqual(item["details"]["attempts"], 4)
        self.assertEqual(network.domain("a.test.github.io"), "test.github.io")
        with self.assertRaises(ValueError):
            network.access("co.uk")
        network.handle(item | {"action": "approve"})
        token = network.access("new.example.co.uk")
        self.assertIn(token, network.active())
        self.assertIsNone(network.access("evil-example.co.uk"))
        with self.assertRaises(ValueError):
            network.handle(item | {"action": "approve"})
        row = next(x for x in network.handle({"action": "list"}) if x["id"] == item["id"])
        network.handle(row | {"action": "revoke"})
        self.assertNotIn(token, network.active())
        self.assertIsNone(network.access("a.example.co.uk"))
        self.assertEqual(len(network.handle({"action": "audit"})), 2)
        if importlib.util.find_spec("h11"):
            from proxy import server

            closed = MagicMock()
            with patch.object(server, "TUNNELS", {closed: token}):
                server.disconnect_revoked()
                closed.shutdown.assert_called_once_with(socket.SHUT_RDWR)

    @unittest.skipUnless(importlib.util.find_spec("h11"), "Requires h11")
    def test_auth_rule_needs_separate_network_permission(self):
        from proxy import server

        handler = MagicMock(path="api.example.com:443", headers={})
        with (
            patch.object(server.rules, "load", return_value=("X-Test", "dummy")),
            patch.object(server.network, "access", return_value=None),
            patch.object(server, "resolve") as resolve,
        ):
            server.Handler.do_CONNECT(handler)
            handler.send_error.assert_called_once_with(403)
            resolve.assert_not_called()

    def test_terminal(self):
        screen = MagicMock()
        screen.getmaxyx.return_value = (20, 62)
        screen.getch.side_effect = [
            curses.KEY_DOWN,
            10,
            curses.KEY_NPAGE,
            27,
            ord("a"),
            10,
            ord("/"),
            ord("b"),
            10,
            ord("d"),
            curses.KEY_LEFT,
            10,
            curses.KEY_RIGHT,
            curses.KEY_F5,
            ord("q"),
        ]
        decisions = []

        def call(req):
            if req["action"] == "list":
                return [
                    dict(id=n, title=n, status="pending", version="v", details={})
                    for n in ["a", "b"]
                ]
            decisions.append(req)
            return {"result": "denied"}

        review.panel(screen, call, True)
        self.assertEqual(decisions, [dict(action="reject", id="b", version="v")])

    def test_guest(self):
        with patch.object(socket, "gethostname", return_value="Laptop.test"):
            self.assertIn(b"hostname: sandbox-Laptop", seed.remote_name())
        for name in seed.FILES:
            self.assertNotIn("format", name)
            self.assertNotIn(name, ["scripts/repository.mk", "scripts/scan.py", "ruff.toml"])
        (self.root / "Makefile").write_bytes(Path("Makefile").read_bytes())
        helptext = subprocess.check_output(["make", "help"], cwd=self.root, text=True)
        for name in ("secret-scan", "format-check", "format-build"):
            self.assertNotIn(name, helptext)
        self.assertIn("security-test", helptext)

    def test_recovery(self):
        path = self.root / "recovery-password"
        path.write_text("example\n")
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            credentials.read(path)
        path.chmod(0o600)
        with (
            patch.object(subprocess, "run", return_value=MagicMock(returncode=0)) as run,
            patch.object(sys, "stdin", io.StringIO("fixed")),
        ):
            credentials.run(self.root, "install", ["ssh", "-T"])
            self.assertNotIn("example", str(run.call_args.args))
            self.assertEqual(run.call_args.kwargs["input"], b"example\n")
        pending = path.with_suffix(".next")
        pending.write_text("replacement\n")
        pending.chmod(0o600)
        with patch.object(credentials, "authenticate", return_value=0):
            credentials.run(self.root, "rotate", ["ssh"])
        self.assertEqual(credentials.read(path), b"replacement\n")

    def test_private_rotation(self):
        path = self.root / "recovery-password"
        path.write_text("test-only\n")
        path.chmod(0o600)
        mock = """
import sys
assert sys.stdin.readline().strip() == "test-only"
print("ready", flush=True)
assert sys.stdin.readline().startswith("vmadmin:")
"""
        credentials.run(self.root, "rotate", [sys.executable, "-c", mock])
        self.assertNotEqual(credentials.read(path), b"test-only\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

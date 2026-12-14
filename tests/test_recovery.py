import os
import sys
import types
import unittest
from unittest.mock import patch, MagicMock

from broker import engine, gateway
from scripts import recovery as r

MISSING = "a" * 64
CONTROL = "b" * 64
TC = "sb-tc-" + "c" * 32


def broker(name=TC, status="exited"):
    return {
        "State": {
            "Status": status,
            "Error": f"failed to set up container networking: network {MISSING} not found",
        },
        "NetworkSettings": {
            "Networks": {
                "codex-sandbox_control": {"NetworkID": CONTROL},
                name: {"NetworkID": MISSING},
            }
        },
    }


class RecoveryTests(unittest.TestCase):
    @patch.object(r, "output", return_value=CONTROL)
    def test_exact_network(self, output):
        for name in (TC, "sb-compose-disposable-qa", "sb-compose-demo"):
            self.assertTrue(r.stale(broker(name)))
        for name in ("other", "sb-tc-x", "sb-compose-", "codex-sandbox_control"):
            self.assertFalse(r.stale(broker(name)))
        self.assertFalse(r.stale(broker(status="running")))
        obj = broker()
        obj["State"]["Error"] = "unrelated"
        self.assertFalse(r.stale(obj))
        output.return_value = CONTROL + "\n" + MISSING
        self.assertFalse(r.stale(broker()))

    @patch.object(r, "output", side_effect=["a" * 64, '[{"Config":{"Labels":{}}}]'])
    def test_wrong_owner(self, _):
        with self.assertRaises(SystemExit):
            r.inspect("broker")

    @patch.object(r, "run")
    @patch.object(r, "report", return_value={k: broker(status="running") for k in r.SERVICES})
    def test_healthy(self, report, run):
        r.restore("ready")
        run.assert_not_called()

    @patch.object(r, "run")
    def test_disabled(self, run):
        with (
            patch.object(r.Path, "exists", return_value=False),
            self.assertRaisesRegex(SystemExit, "stopped"),
        ):
            r.main("ready")
        run.assert_not_called()

    @patch.object(r, "report")
    @patch.object(r.subprocess, "run")
    @patch.object(r, "output", return_value=CONTROL)
    @patch.object(r, "inspect", side_effect=[None, broker()])
    def test_one_retry(self, inspect, output, run, report):
        run.side_effect = [
            None,
            MagicMock(returncode=1),
            MagicMock(returncode=0),
            MagicMock(returncode=1, stderr="private"),
        ]
        with self.assertRaisesRegex(SystemExit, "^Compose startup failed") as err:
            r.restore("restore")
        self.assertNotIn("private", str(err.exception))
        calls = [c.args[0] for c in run.call_args_list[1:]]
        offline = ("docker", "compose", "up", "-d", "--no-build", "--pull", "never")
        self.assertEqual(
            calls, [offline, offline + ("--no-deps", "--force-recreate", "broker"), offline]
        )

    @patch.object(r, "report")
    @patch.object(r, "inspect", return_value=None)
    @patch.object(
        r.subprocess,
        "run",
        side_effect=[None, MagicMock(returncode=1, stderr="no space left on device")],
    )
    def test_permanent_failure(self, run, inspect, report):
        with self.assertRaisesRegex(SystemExit, "VM disk full"):
            r.restore("restore")
        self.assertEqual(run.call_count, 2)

    @patch.object(r.time, "sleep")
    @patch.object(r, "restore")
    @patch.object(r.Path, "is_file", return_value=True)
    @patch.object(
        r,
        "run",
        side_effect=[r.subprocess.TimeoutExpired("docker", 3)] + [MagicMock(returncode=0)] * 4,
    )
    def test_slow_daemon(self, run, is_file, restore, sleep):
        r.main("restore")
        sleep.assert_called_once_with(2)
        restore.assert_called_once_with("restore")

    @patch.dict(os.environ, HOSTNAME="broker")
    def test_disconnect_verified(self):
        client = MagicMock()
        net = client.networks.get.return_value
        net.name = TC
        net.attrs = {"Labels": {engine.SCOPE: TC[3:]}, "Containers": {}}
        obj = client.containers.get.return_value
        obj.attrs = {"NetworkSettings": {"Networks": {TC: {}}}}
        with patch.dict(sys.modules, docker=types.SimpleNamespace()):
            gateway.release(client, TC[3:])
            net.disconnect.assert_not_called()
            client.containers.list.return_value = []
            gateway.release(client, TC[3:])
            net.disconnect.assert_called_once_with(obj)
            net.remove.assert_not_called()
            obj.attrs["NetworkSettings"]["Networks"].clear()
            gateway.release(client, TC[3:])
            net.remove.assert_called_once()

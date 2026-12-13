import base64
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from broker import approvals as store, engine, gateway


class GatewayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        fixed = patch.object(store, "ROOT", Path(folder.name))
        fixed.start()
        self.addCleanup(fixed.stop)
        self.model = {
            "name": "demo",
            "services": {
                "db": {
                    "image": "postgres:17-alpine",
                    "environment": {"APP_PASSWORD": "testprivate"},
                }
            },
        }
        self.req = engine.project(self.model)

    def test_isolated_script_approval(self):
        from sandbox import project

        with tempfile.TemporaryDirectory() as folder, patch.object(project, "ROOT", Path(folder)):
            root = Path(folder)
            (root / "probe.php").write_text("<?php echo 1;")
            (root / ".git").mkdir()
            (root / ".git/private.php").touch()
            (root / ".env").touch()
            args = [
                "--rm",
                "--no-deps",
                "--volume",
                folder + ":/src:ro",
                "--entrypoint",
                "php",
                "db",
                "-n",
                "/src/probe.php",
                "success",
            ]
            spec = project.probe(self.model, args)
            self.assertEqual(list(spec["snapshot"]["files"]), ["probe.php"])
            with self.assertRaises(SystemExit):
                project.probe(self.model, [arg.replace(":ro", ":rw") for arg in args])
        for bad in [
            {"entrypoint": "bash"},
            {"target": "/proc"},
            {"command": ["-n", "/src/../other.php"]},
            {"privileged": True},
        ]:
            with self.assertRaises(ValueError):
                engine.probe_policy("demo", spec | bad)
        body = engine.probe_policy("demo", spec)
        with self.assertRaisesRegex(ValueError, "Approval required"):
            gateway.request(body)
        key = store.digest(body)
        pins = {body["images"][0]: "pin"}
        with store.journal() as db:
            store.decide(db, key, "approved", pins)
        self.assertEqual(gateway.request(body), (key, pins))
        for changed in [
            spec | {"command": spec["command"] + ["extra"]},
            spec | {"snapshot": {"files": {"probe.php": "YQ=="}, "directory": True}},
        ]:
            with self.assertRaisesRegex(ValueError, "Approval required"):
                gateway.request(engine.probe_policy("demo", changed))
        client = MagicMock()
        job = client.containers.create.return_value
        job.wait.side_effect = TimeoutError
        with (
            patch.object(engine, "ensure"),
            patch.object(engine, "volume", return_value=("", "vol", {})),
            self.assertRaises(TimeoutError),
        ):
            engine.run_probe(client, key, body, pins, "probe-test")
        options = client.containers.create.call_args.kwargs
        self.assertEqual(options["network_mode"], "none")
        self.assertEqual(options["volumes"], {"vol": {"bind": "/src", "mode": "ro"}})
        self.assertTrue(options["read_only"])
        job.remove.assert_called_once_with(force=True, v=True)
        client.volumes.get.return_value.remove.assert_called_once()

    def test_denial_review_retry_revoke(self):
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "Approval required"):
                gateway.request(self.req)
        self.assertNotIn("testprivate", store.summary(self.req))
        key = store.digest(self.req)
        with store.journal() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(store.lookup(db, key[:12])[1], self.req)
            store.decide(db, key, "approved", {"ref": "pin"})
        self.assertEqual(gateway.request(self.req), (key, {"ref": "pin"}))
        for change in (
            {"command": ["true"]},
            {"entrypoint": ["true"]},
            {"environment": {"APP_PASSWORD": "new"}},
            {"healthcheck": {"test": ["CMD", "true"]}},
        ):
            altered = copy.deepcopy(self.model)
            altered["services"]["db"].update(change)
            with self.assertRaisesRegex(ValueError, "Approval required"):
                gateway.request(engine.project(altered))
        with store.journal() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM requests WHERE status='pending'").fetchone()[0], 1
            )
            store.decide(db, key, "revoked", {})
            self.assertFalse(gateway.active(db, key))

    def test_wait_and_cleanup(self):
        client = MagicMock()
        key = store.digest(self.req)
        scope = self.req["scope"]
        with store.journal() as db:
            store.submit(db, self.req)
            store.decide(db, key, "approved", {"ref": "pin"})
            db.execute("INSERT INTO projects VALUES(?,?)", (scope, key))
        job = MagicMock()
        job.labels = {engine.SCOPE: scope, engine.LABEL: key, "com.docker.compose.service": "db"}
        job.attrs = {"State": {"Status": "exited", "ExitCode": 12}}
        client.containers.list.return_value = [job]
        data = {"action": "wait", "project": "demo", "targets": ["db"]}
        self.assertEqual(gateway.launch(client, data)["exit"], 12)
        job.labels[engine.SCOPE] = "other"
        with self.assertRaises(ValueError):
            gateway.launch(client, data)
        with self.assertRaises(ValueError):
            gateway.launch(client, {"action": "down", "project": "demo", "volumes": True})
        self.req["services"]["db"]["volumes"] = [{"source": "data"}]
        volumes = [MagicMock() for _ in range(3)]
        client.volumes.list.return_value = volumes
        for vol in volumes:
            vol.name = "sb-" + scope + "-data-data"
            vol.attrs = {"Labels": {engine.SCOPE: scope}}
        volumes[1].attrs = {"Labels": {engine.SCOPE: "other"}}
        volumes[2].name += "-other"
        engine.remove_volumes(client, self.req)
        volumes[0].remove.assert_called_once()
        for vol in volumes[1:]:
            vol.remove.assert_not_called()

    def test_deny_unsafe_compose(self):
        for option in (
            {"privileged": True},
            {"user": "0:0"},
            {"network_mode": "host"},
            {"devices": ["/dev/null"]},
            {"volumes": [{"type": "bind", "source": "/", "target": "/host", "read_only": True}]},
            {"image": "localhost:5000/root:tag"},
            {"ports": [{"target": 80, "host_ip": "0.0.0.0"}]},
        ):
            with self.subTest(option=option), self.assertRaises(ValueError):
                engine.project(
                    {"name": "example", "services": {"x": {"image": "redis:7", **option}}}
                )

    def test_build(self):
        build = {
            "snapshot": {
                "files": {
                    "Dockerfile": base64.b64encode(b"FROM alpine:3.21\nCOPY data /data").decode()
                },
                "directory": True,
            }
        }
        model = {"name": "demo", "services": {"svc": {"build": build}}}
        first = engine.project(model)
        original = store.digest(first)
        build["snapshot"]["files"]["data"] = "YQ=="
        self.assertNotEqual(store.digest(engine.project(model)), original)
        for text in (
            "FROM alpine:3\nRUN --network=host true",
            "FROM alpine:3\nADD http://example.com /test",
            "FROM alpine:3\nCOPY --from=bad / /",
        ):
            build["snapshot"]["files"]["Dockerfile"] = base64.b64encode(text.encode()).decode()
            with self.assertRaises(ValueError):
                engine.project(model)
        with self.assertRaises(ValueError):
            engine.files({"directory": True, "files": {"../secret": "YQ=="}})

    def test_client_defaults_and_options(self):
        data = {
            "Image": "redis:7-bookworm",
            "ExposedPorts": {"6379/tcp": {}},
            "HostConfig": {"PortBindings": {"6379/tcp": [{"HostIp": "", "HostPort": ""}]}},
        }
        body = gateway.tc_policy(data)
        self.assertEqual(body["ports"], [6379])
        for option in (
            {"Privileged": True},
            {"NetworkMode": "host"},
            {"Binds": ["/:/host"]},
            {"CapAdd": ["SYS_ADMIN"]},
            {"PortBindings": {"6379/tcp": [{"HostPort": "80"}]}},
        ):
            with self.assertRaises(ValueError):
                gateway.tc_policy(dict(data, HostConfig=option))
        with self.assertRaises(ValueError):
            gateway.tc_policy(dict(data, Env=["X=1", "X=2"]))
        pins = json.loads(Path("vm/images.json").read_text())
        from scripts.catalog import defaults

        with patch.object(gateway, "CATALOG", {"redis": (defaults()["redis"], pins["redis"])}):
            self.assertTrue(gateway.compatible(None, body)[0].startswith("catalog-"))
            with self.assertRaisesRegex(ValueError, "Approval required"):
                gateway.compatible(None, gateway.tc_policy(dict(data, Cmd=["other"])))

    def test_stale_and_redacted(self):
        with store.journal() as db:
            old = store.submit(db, self.req)[0]
            self.req["services"]["db"]["command"] = ["redis-server", "--requirepass", "sensitive"]
            store.submit(db, self.req)
            with self.assertRaises(ValueError):
                store.decide(db, old, "approved", {})
        self.assertNotIn("sensitive", store.summary(self.req))

    def test_tc_readiness(self):
        cmd = [
            "/bin/sh",
            "-c",
            "while true; do ( true && ( grep -i ':0*1538' /proc/net/tcp* || nc -vz -w 1 localhost 5432 || /bin/bash -c '</dev/tcp/localhost/5432' ) ) && exit 0 || sleep 0.1; done",
        ]
        self.assertEqual(gateway.probe_port(cmd, [5432]), 5432)
        for bad in (["id"], cmd[:2] + [cmd[2] + "; id"], cmd[:2] + ["true"]):
            with self.assertRaises(ValueError):
                gateway.probe_port(bad, [5432])
        with self.assertRaises(ValueError):
            gateway.probe_port(cmd, [6379])
        with self.assertRaisesRegex(ValueError, "Container ID mismatch"):
            gateway.register_probe(None, "cid", {"containerId": "other", "Cmd": cmd})
        relay = MagicMock(destination=("172.18.0.2", 5432))
        with (
            patch.dict(gateway.PROBES, {}),
            patch.dict(gateway.RELAYS, {("cid", 5432): relay}),
            patch.object(gateway.socket, "create_connection") as connect,
        ):
            for removed in (False, True):
                gateway.PROBES["id"] = {
                    "key": ("cid", 5432),
                    "relay": relay,
                    "expires": float("inf"),
                    "state": "created",
                }
                if removed:
                    gateway.forget("cid")
                with self.assertRaises(ValueError):
                    gateway.readiness("id", "start", {"execId": "other"})
                gateway.readiness("id", "start", {"execId": "id", "Detach": False, "Tty": False})
                self.assertEqual(gateway.readiness("id", "json", {})["ExitCode"], int(removed))
            connect.assert_called_once_with(relay.destination, timeout=1)

    def test_no_boot_start(self):
        with patch.dict(
            "sys.modules", {"docker": MagicMock(), "docker.errors": MagicMock(NotFound=LookupError)}
        ):
            from broker import server
        c = MagicMock()
        c.containers.list.return_value = []
        with (
            patch.dict(server.POLICIES, {"x": {"autostart": True}}),
            patch.object(server, "start") as start,
        ):
            server.initialize(c)
            start.assert_not_called()
            c.api.pull.assert_not_called()

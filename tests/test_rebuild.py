import base64
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from broker import approvals as store, engine, gateway
from scripts import review


class RebuildTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "ROOT", self.root))
        self.client = MagicMock()
        self.client.api.inspect_distribution.return_value = {
            "Descriptor": {"digest": "sha256:" + "a" * 64}
        }
        self.paths = [["api", "quarkus-app/"]]
        self.files = {
            "Dockerfile": self.encode(
                'FROM eclipse-temurin:21-jre\nWORKDIR /app\nCOPY quarkus-app/ ./\nEXPOSE 8080\nENTRYPOINT ["java","-jar","quarkus-run.jar"]'
            ),
            "quarkus-app/app.jar": self.encode("first"),
            "fixed": self.encode("keep"),
        }
        self.service = {
            "environment": {"APP_VALUE": "private-data"},
            "build": {"snapshot": {"files": self.files, "directory": True}},
        }
        self.model = {"name": "disposable-t01-api", "services": {"api": self.service}}

    def encode(self, s):
        return base64.b64encode(s.encode()).decode()

    def call(self, request):
        return store.review(self.client, request)

    def submit(self):
        with store.journal() as db:
            return store.submit(db, engine.project(self.model))

    def trust(self, convert=False):
        key, state, _ = self.submit()
        self.assertEqual(state, "pending")
        row = self.call(dict(action="review", id=key))
        if convert:
            self.call(dict(action="approve", id=key, version=row["version"]))
            row = self.call(dict(action="inspect", id=key))
        self.assertEqual(row["choices"], self.paths)
        self.call(dict(action="trust", id=key, version=row["version"], paths=self.paths))
        return key

    def test_boundaries(self):
        key = self.trust(True)
        self.files["quarkus-app/new.jar"] = self.encode("second")
        self.assertEqual(self.submit()[:2], (key, "approved"))
        with patch.dict(self.files, {"fixed": self.encode("changed")}):
            self.assertEqual(self.submit()[1], "pending")
        with patch.dict(self.files, {"quarkus-app/setup.sh": self.encode("changed")}):
            self.assertEqual(self.submit()[1], "pending")
        with patch.dict(self.service, {"command": ["other"]}):
            self.assertEqual(self.submit()[1], "pending")
        with patch.dict(self.model, {"name": "other"}):
            self.assertEqual(self.submit()[1], "pending")
        for extra in ("RUN true", "COPY * ./", "COPY ../ ./"):
            with patch.dict(self.files, {"Dockerfile": self.encode("FROM alpine:3\n" + extra)}):
                self.assertFalse(store.eligible(engine.project(self.model)))
                self.assertEqual(self.submit()[1], "pending")
        row = self.call(dict(action="inspect", id=key))
        self.call(dict(action="revoke", id=key, version=row["version"]))
        self.assertNotEqual(self.submit()[1], "approved")
        self.client.containers.list.assert_called_with(
            all=True, filters={"label": "local.sandbox.request=" + key}
        )

    def test_denial_precedes_rebuild_and_import(self):
        with patch.dict(self.files, {"quarkus-app/app.jar": self.encode("denied")}):
            denied = self.submit()[0]
            row = self.call(dict(action="inspect", id=denied))
            self.call(dict(action="reject", id=denied, version=row["version"]))
        key = self.trust()
        bundle = self.call(dict(action="export"))
        with patch.dict(self.files, {"quarkus-app/app.jar": self.encode("denied")}):
            self.assertEqual(self.submit()[1], "rejected")
        row = self.call(dict(action="inspect", id=key))
        self.call(dict(action="revoke", id=key, version=row["version"]))
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.call(
                dict(
                    action="import",
                    bundle=bundle,
                    previous=store.digest(self.call(dict(action="export"))),
                )
            )
        self.assertEqual(self.submit()[1], "revoked")

    def test_selection_and_fixed_settings(self):
        key = self.submit()[0]
        row = self.call(dict(action="review", id=key))
        for paths in ([["api", ""]], [["other", "quarkus-app/"]], [["api", "../"]]):
            with self.assertRaises(ValueError):
                self.call(dict(action="trust", id=key, version=row["version"], paths=paths))
        self.trust()
        for change in (
            {"environment": {"APP_VALUE": "changed"}},
            {"entrypoint": ["different"]},
            {"expose": [8080]},
        ):
            with patch.dict(self.service, change):
                self.assertEqual(self.submit()[1], "pending")
        with patch.dict(
            self.files,
            {"Dockerfile": self.encode("FROM eclipse-temurin:22-jre\nCOPY quarkus-app/ ./")},
        ):
            self.assertEqual(self.submit()[1], "pending")

    def test_busy_review(self):
        key = self.trust()
        with store.journal():
            row = self.call(dict(action="list"))[0]
            self.assertIn(key, self.call(dict(action="export"))["policies"])
            with self.assertRaisesRegex(ValueError, "Broker busy"):
                self.call(dict(action="revoke", id=key, version=row["version"]))

    def test_signed_restore(self):
        key = self.trust()
        host = self.root / "host"
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        review.backup("approvals-export", self.call, host)
        target = host / "policies/docker-policies.json"
        data = target.read_text()
        self.assertNotIn("private-data", data)
        self.assertNotIn(self.files["quarkus-app/app.jar"], data)
        vm = self.root / "fresh"
        vm.mkdir()
        with patch.object(store, "ROOT", vm), patch("builtins.input", return_value="IMPORT"):
            target.write_text(data + " ")
            with self.assertRaises(ValueError):
                review.backup("approvals-import", self.call, host)
            target.write_text(data)
            review.backup("approvals-import", self.call, host)
            self.files["quarkus-app/app.jar"] = self.encode("new")
            self.assertEqual(self.submit()[:2], (key, "approved"))
            self.assertEqual(self.call({"action": "export"}), json.loads(data))
            self.assertEqual(self.call({"action": "list"})[0]["details"]["uses"], 1)
            with store.journal() as db:
                self.assertEqual(store.lookup(db, key)[1], engine.project(self.model))

    def test_redeploy(self):
        self.trust()
        self.enterContext(patch.dict("sys.modules", {"docker": MagicMock()}))
        with (
            patch.object(gateway, "instances", return_value=[]),
            patch.object(engine, "managed_network"),
            patch.object(engine, "build_image", side_effect=["first", "second"]) as build,
            patch.object(
                engine.subprocess, "run", return_value=MagicMock(returncode=0, stdout="", stderr="")
            ),
        ):
            data = dict(action="up", project=self.model["name"], model=self.model)
            gateway.launch(self.client, data)
            self.client.images.get.return_value.id = "first"
            gateway.launch(self.client, data)
            self.files["quarkus-app/app.jar"] = self.encode("changed")
            gateway.launch(self.client, data)
            self.assertEqual(build.call_count, 2)

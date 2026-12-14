import base64
import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from broker import approvals, engine, fixtures
from sandbox import project

DOCKERFILE = b"FROM eclipse-temurin:21-jre\nWORKDIR /app\nCOPY quarkus-app/ ./\nEXPOSE 8080"
BASE = "docker.io/library/eclipse-temurin:21-jre"
PIN = "docker.io/library/eclipse-temurin@sha256:" + "a" * 64


class StagedTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(approvals, "ROOT", root))
        self.enterContext(patch.object(project, "ROOT", root))
        self.stage = root / "stage"
        self.stage.mkdir()
        (self.stage / "Dockerfile").write_bytes(DOCKERFILE)

    def upload(self, content):
        chunks = []
        for i in range(0, len(content), fixtures.CHUNK):
            block = content[i : i + fixtures.CHUNK]
            key = hashlib.sha256(block).hexdigest()
            fixtures.put({"sha256": key, "data": base64.b64encode(block).decode()})
            chunks.append(key)
        return {
            "sha256": hashlib.sha256(content).hexdigest(),
            "size": len(content),
            "chunks": chunks,
        }

    def test_limit(self):
        # Exercise the full size with deduplicated content and bounded memory.
        block = b"x" * fixtures.CHUNK
        entry = self.upload(block)
        h = hashlib.sha256()
        for _ in range(255):
            h.update(block)
        end = block[: -len(DOCKERFILE)]
        h.update(end)
        item = {
            "size": fixtures.BUILD - len(DOCKERFILE),
            "chunks": entry["chunks"] * 255 + self.upload(end)["chunks"],
            "sha256": h.hexdigest(),
        }
        files = {"Dockerfile": base64.b64encode(DOCKERFILE).decode(), "app.jar": item}
        snapshot = {"directory": True, "files": files}
        self.assertEqual(engine.instructions({"snapshot": snapshot})[0], BASE)
        item["size"] += 1
        with self.assertRaisesRegex(ValueError, "Snapshot too large"):
            engine.instructions({"snapshot": snapshot})
        with (self.stage / "big").open("wb") as stream:
            stream.truncate(item["size"])
        with self.assertRaises(SystemExit):
            project.snapshot(self.stage)

    def test_offline(self):
        raw = b"jar" * 6000000
        (self.stage / "app.jar").write_bytes(raw)
        with patch.object(project, "chunked", side_effect=self.upload):
            snapshot = project.snapshot(self.stage)
        model = {"name": "example", "services": {"api": {"build": {"snapshot": snapshot}}}}
        body = engine.project(model)
        build = body["services"]["api"]["build"]
        self.assertEqual(body["images"], [BASE])
        self.assertIn(hashlib.sha256(raw).hexdigest(), approvals.summary(body))
        client = MagicMock()

        def verify(**opts):
            self.assertEqual(opts["network_mode"], "none")
            self.assertFalse(opts["pull"] or opts["use_config_proxy"])
            with tarfile.open(fileobj=opts["fileobj"]) as archive:
                self.assertEqual(archive.extractfile("app.jar").read(), raw)
                self.assertEqual(
                    archive.extractfile("Dockerfile").readline(), ("FROM " + PIN + "\n").encode()
                )
            return MagicMock(id="built"), []

        client.images.build.side_effect = verify
        with patch.object(engine, "ensure", return_value=MagicMock(attrs={"Config": {}})):
            self.assertEqual(engine.build_image(client, build, {BASE: PIN}), "built")
        ref = snapshot["files"]["app.jar"]
        with self.assertRaises(ValueError):
            fixtures.read(ref)
        (approvals.ROOT / "chunks" / ref["chunks"][0]).write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            engine.project(model)
        with self.assertRaises(ValueError):
            engine.archive(snapshot["files"], io.BytesIO())

    def test_chunk_boundary(self):
        entry = self.upload(b"x" * (fixtures.CHUNK - 5) + b"-----BEGIN " + b"PRIVATE KEY-----")
        with self.assertRaisesRegex(ValueError, "Private key refused"):
            engine.files({"directory": True, "files": {"artifact": entry}}, build=True)
        for name in (".git/config", ".npmrc", "dist/output", "private.pem"):
            with self.assertRaises(ValueError):
                engine.files({"directory": True, "files": {name: entry}}, build=True)

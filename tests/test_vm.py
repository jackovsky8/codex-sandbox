import base64
import io
import os
import pathlib
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from vm import seed


class GuestTests(unittest.TestCase):
    def test_incomplete_vm_state(self):
        if not os.geteuid():
            self.skipTest("VirtualBox management requires a non-root account")
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            script = pathlib.Path("vm/virtualbox/manage.sh")
            (root / script.parent).mkdir(parents=True)
            shutil.copy(script, root / script)
            shutil.copy("vm/config.example.env", root / "vm")
            state = root / ".vm/codex-sandbox"
            state.mkdir(parents=True)

            def manage(action):
                return subprocess.run(
                    ["bash", script, action], cwd=root, capture_output=True, text=True
                )

            self.assertEqual(manage("destroy").returncode, 0)
            self.assertFalse(state.exists())
            self.assertEqual(manage("destroy").returncode, 0)
            state.mkdir()
            disk = state / "disk.vdi"
            disk.write_bytes(b"keep")
            self.assertNotEqual(manage("destroy").returncode, 0)
            self.assertNotEqual(manage("create").returncode, 0)
            self.assertEqual(disk.read_bytes(), b"keep")

    def test_seed_contains_only_source(self):
        rendered = seed.render("!")
        encoded = rendered.split("content: '", 1)[1].split("'", 1)[0]
        self.assertNotIn("@PASSWORD_HASH@", rendered)
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(encoded))) as archive:
            names = set(archive.getnames())
            self.assertTrue(
                {
                    "vm/bootstrap.sh",
                    "config/catalog.json",
                    "sandbox/Dockerfile",
                    "vm/modules/firewall.sh",
                    ".env.example",
                }
                <= names
            )
            self.assertFalse(
                {
                    ".env",
                    "config/approved.json",
                    "config/candidates.json",
                    "vm/config.env",
                    ".remote-enabled",
                    ".vm-enabled",
                }
                & names
            )
            for entry in archive:
                self.assertTrue(entry.isfile())
                self.assertEqual(
                    archive.extractfile(entry).read(), pathlib.Path(entry.name).read_bytes()
                )

    @unittest.skipUnless(shutil.which("cloud-init"), "cloud-init unavailable")
    def test_cloud_schema(self):
        with tempfile.NamedTemporaryFile("w") as f:
            f.write(seed.render("!"))
            f.flush()
            subprocess.run(["cloud-init", "schema", "-c", f.name], check=True)

    def test_restore_does_not_build_or_pull(self):
        commands = subprocess.check_output(["make", "-n", "restore"], text=True)
        self.assertIn("up -d --no-build --pull never", commands)
        self.assertNotIn("--build", commands)

    def test_cpu_cap(self):
        for count, expected in ((2, 2), (8, 4)):
            env = dict(os.environ, OMP_NUM_THREADS=str(count))
            value = subprocess.check_output(
                ["make", "-s", "--eval=print-limit:;@echo $(SANDBOX_CPUS)", "print-limit"],
                env=env,
                text=True,
            )
            self.assertEqual(value.strip(), str(expected))

    def test_guest_preflight_rejects_non_root(self):
        if not os.geteuid():
            self.skipTest("Never run bootstrap as root during tests")
        result = subprocess.run(["bash", "vm/bootstrap.sh"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Requires root", result.stderr)

    def test_service(self):
        if shutil.which("systemd-analyze"):
            subprocess.run(
                ["systemd-analyze", "verify", "vm/systemd/codex-sandbox.service"], check=True
            )
        service = pathlib.Path("vm/systemd/codex-sandbox.service").read_text()
        self.assertIn("ConditionPathExists=/opt/codex-sandbox/.vm-enabled", service)
        self.assertIn("Requires=docker.service", service)

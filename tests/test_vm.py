import base64
import io
import json
import os
import pathlib
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from unittest.mock import patch

import yaml

from vm import first_boot, seed
from vm.virtualbox import paste


class GuestTests(unittest.TestCase):
    def setUp(self):
        # Developer overrides must not trigger registry calls during offline tests.
        base = first_boot.catalog.defaults()
        snapshot = first_boot.catalog.snapshot(
            base,
            {
                name: ref
                for name, ref in json.loads(first_boot.LOCK.read_text()).items()
                if name in base
            },
        )
        fixed = patch.object(first_boot, "locked_policy", return_value=snapshot)
        fixed.start()
        self.addCleanup(fixed.stop)

    def test_sandbox_login(self):
        files = yaml.safe_load(seed.render("!"))["write_files"]
        script = next(f["content"] for f in files if f["path"].endswith("/codex-sandbox.sh"))
        mocks = """
id() { echo "$LOGIN_USER"; }
cloud-init() { echo "cloud-init $*"; return "$RESULT"; }
sudo() { echo "sudo $*"; }
"""
        with tempfile.TemporaryDirectory() as home:

            def login(user="vmadmin", status=0, flags="-ic"):
                return subprocess.run(
                    ["bash", "--noprofile", "--norc", flags, mocks + script],
                    env={"HOME": home, "LOGIN_USER": user, "RESULT": str(status)},
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout

            self.assertIn("cloud-init status --wait --long\nsudo sandbox shell", login())
            self.assertNotIn("sudo sandbox shell", login(status=1))
            self.assertEqual(login(user="sandbox"), "")
            self.assertEqual(login(flags="-c"), "")
            pathlib.Path(home, ".skip-sandbox").touch()
            self.assertEqual(login(), "")

    def test_pinned_cloud_config(self):
        _, images, digest = first_boot.read_lock()
        rendered = seed.render("!", approval=digest)
        self.assertIn(f"VM_IMAGE_APPROVAL={digest}", rendered)
        self.assertNotIn("@IMAGE_APPROVAL@", rendered)
        self.assertTrue({"postgres", "redis", "keycloak", "wiremock"} <= set(images))

    @patch("vm.first_boot.subprocess.run")
    def test_first_boot(self, run):
        raw, images, digest = first_boot.read_lock()
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / "config").mkdir()
            with (
                patch.object(first_boot, "ROOT", root),
                patch.object(first_boot, "read_lock", return_value=(raw, images, digest)),
            ):
                with self.assertRaises(SystemExit):
                    first_boot.start("wrong")
                run.assert_not_called()
                first_boot.start(digest)
                commands = [c.args[0] for c in run.call_args_list]
                self.assertFalse(any(c[:2] == ("docker", "pull") for c in commands))
                restore = commands.index(("make", "restore"))
                self.assertEqual(commands[restore + 1], ("make", "doctor"))
                self.assertEqual(commands[-2:], [("make", "vm-security-test"), ("make", "doctor")])
                self.assertTrue((root / ".vm-enabled").exists())
                self.assertEqual((root / "config/approved.json").read_bytes(), raw)

    @patch("vm.first_boot.subprocess.run")
    def test_failed_checks_stop_stack(self, run):
        def simulate(cmd, **kwargs):
            if cmd == ("make", "vm-security-test"):
                raise subprocess.CalledProcessError(1, cmd)

        run.side_effect = simulate
        lock = first_boot.read_lock()
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / "config").mkdir()
            with (
                patch.object(first_boot, "ROOT", root),
                patch.object(first_boot, "read_lock", return_value=lock),
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    first_boot.start(lock[2])
                self.assertEqual(run.call_args.args[0], ("make", "stop"))
                self.assertFalse((root / ".vm-enabled").exists())
                (root / "config/approved.json").write_text("{}")
                with self.assertRaises(SystemExit):
                    first_boot.start(lock[2])

    def test_ssh_opt_in(self):
        default = seed.render("!")
        self.assertNotIn("ssh_authorized_keys", default)
        self.assertNotIn("ssh-source", default)
        with tempfile.TemporaryDirectory() as work:
            identity = pathlib.Path(work) / "identity"
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-C",
                    "private-comment",
                    "-f",
                    str(identity),
                ],
                check=True,
            )
            public = identity.with_suffix(".pub")
            key = seed.public_key(public)
            rendered = seed.render("!", ssh_key=key)
            self.assertIn("ssh_authorized_keys:", rendered)
            self.assertIn(key, rendered)
            self.assertNotIn("private-comment", rendered)
            self.assertNotIn("PRIVATE KEY", rendered)
            self.assertIn("10.0.2.2/32", rendered)
            self.assertIn("ssh_pwauth: false", rendered)
            with self.assertRaises(ValueError):
                seed.public_key(identity)
            for invalid in ("ssh-ed25519 invalid", key + "\n" + key, "command=run " + key):
                public.write_text(invalid)
                with self.assertRaises(ValueError):
                    seed.public_key(public)

    def test_keyboard_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            defaults = pathlib.Path(folder) / "keyboard"
            self.assertEqual(seed.keyboard_layout("auto", defaults), "us")
            defaults.write_text('XKBLAYOUT="at"\n')
            layout = seed.keyboard_layout("auto", defaults)
            self.assertEqual(layout, "at")
            self.assertIn("layout: at", seed.render("!", layout))
            self.assertEqual(seed.keyboard_layout("de", defaults), "de")
            with self.assertRaises(SystemExit):
                seed.keyboard_layout("invalid", defaults)

    @patch("vm.virtualbox.paste.subprocess.run")
    def test_console_paste(self, run):
        for text in ("abc\nreboot", "tab\t", "a" * 513):
            with self.assertRaises(ValueError):
                paste.send("test", "us", text)
        run.assert_not_called()
        paste.send("test", "at", "@")
        self.assertEqual(run.call_args.args[0][4:], ["e0", "38", "10", "90", "e0", "b8"])
        self.assertEqual(paste.keys("us")["@"], [42, 3, 131, 170])
        self.assertEqual(paste.keys("at")["z"], paste.keys("us")["y"])
        for layout in ("us", "at", "de"):
            for codes in paste.keys(layout).values():
                self.assertNotIn(0x1C, codes)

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
                    "config/services.yaml",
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
            f.write(seed.render("!", approval=first_boot.read_lock()[2]))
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

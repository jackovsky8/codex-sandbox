import json
import os
from pathlib import Path
import pty
import shutil
import subprocess
import tempfile
import unittest

import yaml

from vm import seed, first_boot
from scripts import catalog


class RemoteTests(unittest.TestCase):
    def test_policy_gate(self):
        services = catalog.defaults()
        pins = json.loads(first_boot.LOCK.read_text())
        policy = catalog.snapshot(services, {name: pins[name] for name in services})
        self.assertTrue(seed.is_default_policy(policy))
        policy["services"]["redis"]["memory"] = "512m"
        self.assertFalse(seed.is_default_policy(policy))

    def test_automatic_seed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = root / "test"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
            # Run a clean installer snapshot without the user's private service definitions.
            for name in seed.FILES:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(name, target)
            pins = json.loads(first_boot.LOCK.read_text())
            (root / "vm/images.json").write_text(
                json.dumps({k: pins[k] for k in catalog.defaults()})
            )
            master, slave = pty.openpty()
            try:
                subprocess.run(
                    ["python3", "vm/seed.py", root, "--remote"],
                    check=True,
                    stdin=slave,
                    cwd=root,
                    timeout=10,
                    env=dict(os.environ, VM_SSH_PUBLIC_KEY=str(key) + ".pub"),
                )
            finally:
                os.close(master)
                os.close(slave)
            raw = (root / "user-data").read_text()
            config = yaml.safe_load(raw)
            self.assertIn("/dev/ttyS1", str(config["runcmd"]))
            self.assertIn("ssh_authorized_keys", config["users"][0])
            self.assertNotIn((root / "recovery-password").read_text().strip(), raw)
            self.assertEqual((root / "recovery-password").stat().st_mode & 0o777, 0o600)
            if shutil.which("cloud-init"):
                subprocess.run(["cloud-init", "schema", "-c", root / "user-data"], check=True)

    def test_host_transport(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = root / "launcher-key"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
            shutil.copy(root / "launcher-key.pub", root / "host-key.serial")
            ssh = root / "ssh"
            ssh.write_text('#!/bin/bash\necho "$@"\nbash -n -c "${!#}"\n')
            ssh.chmod(0o700)
            code = """
set -eu
state=$1
root=$PWD
VM_NAME=example
VM_SSH_PUBLIC_KEY=$state/launcher-key.pub
port=2222
info='VMState="poweroff"'
vbox() { echo "$*"; }
id=example
ssh-keyscan() { echo ssh-ed25519; }
set -- remote
source vm/virtualbox/remote.sh
"""
            result = subprocess.check_output(
                ["bash", "-c", code, "test", folder],
                text=True,
                env=dict(os.environ, PATH=folder + ":" + os.environ["PATH"]),
            )
            self.assertIn("startvm example --type headless", result)
            self.assertIn("first-boot-pending", result)
            self.assertIn("launcher-v4", result)
            self.assertIn("review-v17", result)
            self.assertIn("cloud-init status --wait --long", result)
            self.assertIn("StrictHostKeyChecking=yes", result)
            self.assertIn("sudo -n -H -u sandbox", result)
            pinned = (root / "known_hosts").read_bytes()
            (root / "host-key.serial").write_text("changed")
            subprocess.check_call(
                ["bash", "-c", code, "test", folder],
                stdout=subprocess.DEVNULL,
                env=dict(os.environ, PATH=folder + ":" + os.environ["PATH"]),
            )
            self.assertEqual(pinned, (root / "known_hosts").read_bytes())

    def test_pending_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "managed").touch()
            (root / "tests").mkdir()
            (root / "vm/modules").mkdir(parents=True)
            (root / "vm/modules/systemd.sh").touch()
            (root / "security.sh").write_text("updated")
            pending = root / "first-boot-pending"
            pending.write_text("a" * 64)
            log = root / "cloud-init-output.log"
            log.write_text("unrelated failure")
            script = Path("vm/remote.sh").read_text()
            script = script.replace("/etc/codex-sandbox", folder).replace("/root/provision", folder)
            script = script.replace("/var/log/cloud-init-output.log", str(log))
            script = script.replace("$EUID == 0", "1 == 1")
            script = script.split("    install -o root")[0] + "    exit 0\nfi\n"
            mocks = """
python3() { echo "$DIGEST"; }
id() { echo 1001; }
runuser() {
    if [[ "$*" == *" tar xzf "* ]]; then cat >/dev/null; return; fi
    echo "$@" >> calls
    return "$RESULT"
}
"""

            def retry(digest="a" * 64, result=0):
                return subprocess.run(
                    ["bash", "-c", mocks + script, str(root / "vm/remote.sh"), "install"],
                    env=dict(os.environ, DIGEST=digest, RESULT=str(result)),
                    capture_output=True,
                    text=True,
                ).returncode

            self.assertNotEqual(retry(), 0)
            log.write_text("Service not ready: keycloak\n")
            self.assertNotEqual(retry("b" * 64), 0)
            self.assertFalse((root / "calls").exists())
            self.assertNotEqual(retry(result=1), 0)
            self.assertTrue(pending.exists())
            self.assertEqual(retry(), 0)
            self.assertFalse(pending.exists())
            self.assertIn("first_boot.py start " + "a" * 64, (root / "calls").read_text())

    def test_pairing(self):
        command = yaml.safe_load(Path("compose.remote.yaml").read_text())["services"]["codex"][
            "command"
        ]
        self.assertEqual(
            command, ["codex", "app-server", "--remote-control", "--listen", "unix://"]
        )
        script = Path("scripts/pair.sh").read_text()
        with tempfile.TemporaryDirectory() as folder:
            mocks = """
sleep() { :; }
timeout() {
    if [[ -n $ERROR ]]; then echo "$ERROR"; return 1; fi
    if [[ ! -f ready ]]; then
        touch ready
        echo 'unavailable until enrollment completes'
        return 1
    fi
    echo paired
}
"""
            for error in ("", "denied", "unavailable until enrollment completes"):
                result = subprocess.run(
                    ["bash", "-c", mocks + script],
                    cwd=folder,
                    env=dict(os.environ, ERROR=error),
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, int(bool(error)))
                self.assertEqual("paired" in result.stdout, not error)

    def test_guest_lifecycle(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "managed").touch()
            (root / ".vm-enabled").touch()
            (root / "Makefile").write_text("stack-remote-start:\n")
            script = Path("vm/remote.sh").read_text()
            for path in [
                "/etc/codex-sandbox",
                "/opt/codex-sandbox",
                "/home/sandbox",
                "/run/user/$EUID",
            ]:
                script = script.replace(path, folder)
            mocks = """
id() { echo sandbox; }
timeout() { [[ $1 == --foreground && ! -t 0 ]] || exit 99; shift 4; "$@"; }
sleep() { :; }
docker() { test -f signed-in; }
make() {
    echo "$2" >> calls
    case "$2" in
        ready) if test -f fail-check; then echo unavailable >&2; return 1; fi ;;
        login) touch signed-in ;;
        stack-remote-start) touch .remote-enabled ;;
        stack-remote-status) test -f .remote-enabled ;;
        stack-remote-stop) rm .remote-enabled ;;
    esac
}
"""

            def run(action):
                return subprocess.run(
                    ["bash", "-c", mocks + script, "test", action], capture_output=True, text=True
                )

            for action in ["remote", "remote", "remote-status", "remote-pair", "remote-stop"]:
                result = run(action)
                self.assertEqual(result.returncode, 0, result.stderr)
            calls = (root / "calls").read_text().splitlines()
            self.assertEqual(calls.count("login"), 1)
            self.assertEqual(calls.count("stack-remote-start"), 1)
            self.assertEqual(calls.count("stack-remote-pair"), 2)
            self.assertFalse((root / ".remote-enabled").exists())
            (root / "fail-check").touch()
            failed = run("remote")
            self.assertNotEqual(failed.returncode, 0)
            self.assertNotIn("12/12", failed.stderr)
            self.assertIn("unavailable", failed.stderr)
            (root / "first-boot-pending").touch()
            self.assertNotEqual(run("remote").returncode, 0)

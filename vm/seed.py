"""Generate private NoCloud media inputs from a strictly selected source tree."""

import base64
import getpass
import hashlib
import io
import os
import pathlib
import re
import secrets
import socket
import subprocess
import sys
import tarfile
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
FILES = """Makefile compose.yaml compose.remote.yaml compose.bwrap.yaml
tools/bwrap/check.sh tools/bwrap/extra-rules.json tools/bwrap/probe.py tools/bwrap/README.md .env.example README.md SECURITY.md
config/services.yaml config/services.example.yaml broker/policy.py scripts/catalog.py scripts/images.py tests/test_catalog.py config/domains.txt sandbox/AGENTS.md sandbox/config.toml
sandbox/playwright.sh sandbox/browser.cjs sandbox/tunnel.cjs sandbox/e2e.sh sandbox/toolchains.sh sandbox/toolchains-init.sh sandbox/workspace.sh sandbox/workspace.py sandbox/sandbox-toolchains/SKILL.md
sandbox/servicectl sandbox/settings.xml scripts/setup.sh scripts/recovery.py scripts/pair.sh scripts/resolve.py
tests/security.sh vm/bootstrap.sh vm/cloud-init.yaml vm/seed.py vm/first_boot.py vm/images.json
vm/README.md vm/config.example.env vm/systemd/codex-sandbox.service
broker/browser.py broker/fixtures.py broker/server.py broker/approvals.py broker/engine.py broker/gateway.py sandbox/project.py sandbox/gh.py
tests/services.sh tests/test_gateway.py tests/integration.sh tests/java/pom.xml tests/java/Smoke.java
proxy/network.py proxy/server.py proxy/rules.py proxy/https.py proxy/admin.py tests/test_auth.py tests/test_broker.py tests/test_proxy.py tests/test_vm.py
vm/modules/prerequisites.sh vm/modules/users.sh vm/modules/hardening.sh vm/modules/firewall.sh
vm/remote.sh vm/virtualbox/remote.sh tests/test_remote.py vm/modules/docker.sh vm/modules/systemd.sh vm/modules/verify.sh vm/virtualbox/manage.sh vm/virtualbox/paste.py
""".split()


for folder in ("broker", "sandbox", "proxy"):
    FILES.extend(f"{folder}/{f}" for f in ("Dockerfile", ".dockerignore"))


def bundle(overrides=None, compression="gz"):
    overrides = overrides or {}
    files = [ROOT / f for f in FILES]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=f"w:{compression}") as archive:
        for path in sorted(files):
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"Expected regular source file: {path}")
            name = str(path.relative_to(ROOT))
            if name not in overrides:
                archive.add(path, arcname=name, recursive=False)
        for name, raw in overrides.items():
            entry = tarfile.TarInfo(name)
            entry.mode = 0o600
            entry.size = len(raw)
            archive.addfile(entry, io.BytesIO(raw))
    return buf.getvalue()


def keyboard_layout(requested, defaults=pathlib.Path("/etc/default/keyboard")):
    if requested == "auto":
        if defaults.is_file():
            for line in defaults.read_text().splitlines():
                if line.startswith("XKBLAYOUT="):
                    layout = line.split("=", 1)[1].strip().strip("\"'").split(",")[0]
                    if layout in ("at", "de", "us"):
                        return layout
        return "us"
    if requested not in ("at", "de", "us"):
        sys.exit("VM_KEYBOARD_LAYOUT must be auto, at, de or us")
    return requested


def public_key(filename):
    path = pathlib.Path(filename).expanduser()
    if path.suffix != ".pub" or not path.is_file():
        raise ValueError("VM_SSH_PUBLIC_KEY must point to an existing .pub file")
    lines = path.read_text().strip().splitlines()
    if len(lines) != 1:
        raise ValueError("Provide exactly one OpenSSH public key")
    fields = lines[0].split()
    if (
        len(fields) < 2
        or not re.fullmatch(r"ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)", fields[0])
        or not re.fullmatch(r"[a-zA-Z0-9+/]+={0,2}", fields[1])
    ):
        raise ValueError("Expected a plain OpenSSH public key without options")
    key = " ".join(fields[:2])
    result = subprocess.run(
        ["ssh-keygen", "-lf", "-"], input=key + "\n", text=True, capture_output=True
    )
    if result.returncode:
        raise ValueError("ssh-keygen rejected the public key")
    print("SSH key for vmadmin:", result.stdout.strip(), file=sys.stderr)
    return key


def is_default_policy(policy):
    from scripts import catalog

    return hashlib.sha256(catalog.encode(policy)).hexdigest() == (
        "b2fcbd0e4adb84aa510d6a190ae739da41b05681e1a51e5c77447e05cbaf137f"
    )


def remote_name():
    host = re.sub(r"[^a-zA-Z0-9-]+", "-", socket.gethostname().split(".")[0]).strip("-")
    label = ("sandbox-" + (host or "host"))[:63].rstrip("-")
    return (
        (ROOT / "compose.remote.yaml")
        .read_bytes()
        .replace(b"  codex:\n", f"  codex:\n    hostname: {label}\n".encode(), 1)
    )


def render(password_hash, layout="us", approval="", policy=None, ssh_key=None):
    overrides = {"compose.remote.yaml": remote_name()} if ssh_key else {}
    if policy is not None:
        from scripts import catalog

        local = {k: v for k, v in policy["services"].items() if k not in catalog.defaults()}
        overrides["vm/images.json"] = catalog.encode(policy["images"])
        if local:
            overrides["config/services.local.yaml"] = catalog.encode({"services": local})
        approval = hashlib.sha256(catalog.encode(policy)).hexdigest()
    template = (ROOT / "vm/cloud-init.yaml").read_text()
    if ssh_key:
        template = template.replace(
            "    groups: [sudo]", f"    groups: [sudo]\n    ssh_authorized_keys:\n      - {ssh_key}"
        )
        template = template.replace(
            "write_files:\n",
            """write_files:
  - path: /etc/codex-sandbox/ssh-source
    permissions: '0600'
    content: '10.0.2.2/32'
""",
            1,
        )
    template = template.replace("@IMAGE_APPROVAL@", approval)
    template = template.replace("layout: us", f"layout: {layout}", 1)
    return template.replace("@PASSWORD_HASH@", password_hash).replace(
        "@PAYLOAD@", base64.b64encode(bundle(overrides)).decode()
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--initial-archive"]:
        local = ROOT / "config/services.local.yaml"
        sys.stdout.buffer.write(
            bundle({"config/services.local.yaml": local.read_bytes()} if local.exists() else {})
        )
    elif sys.argv[1:] == ["--ssh-archive"]:
        # Stream the installer to the pinned SSH session after sudo authentication.
        sys.stdout.buffer.write(bundle({"compose.remote.yaml": remote_name()}, compression="xz"))
    elif sys.argv[1:] == ["--archive"]:
        sys.stdout.buffer.write(bundle())
    else:
        os.umask(0o077)
        directory = pathlib.Path(sys.argv[1])
        if not directory.is_dir() or directory.stat().st_mode & 0o077:
            sys.exit("Use an existing private directory (mode 0700)")
        if any((directory / f).exists() for f in ("user-data", "meta-data", "keyboard-layout")):
            sys.exit("Seed already exists. Move the private seed aside before regenerating.")
        layout = keyboard_layout(os.environ.get("VM_KEYBOARD_LAYOUT", "auto"))
        key_path = os.environ.get("VM_SSH_PUBLIC_KEY")
        try:
            ssh_key = public_key(key_path) if key_path else None
        except (ValueError, OSError) as exc:
            sys.exit(f"SSH setup failed: {exc}")
        if not sys.stdin.isatty():
            sys.exit("Run in an interactive terminal")
        from first_boot import approve, locked_policy

        try:
            automatic = sys.argv[2:] == ["--remote"]
            if automatic:
                if not ssh_key:
                    sys.exit("Remote setup requires SSH")
                password = secrets.token_urlsafe(32)
                with (directory / "recovery-password").open("x") as recovery:
                    recovery.write(password + "\n")
                policy = locked_policy(True)
                if not is_default_policy(policy):
                    policy = approve(policy=policy)
            else:
                password = getpass.getpass("New vmadmin console password (16+ characters): ")
                if len(password) < 16 or password != getpass.getpass("Confirm password: "):
                    sys.exit("Password too short or mismatch")
                policy = approve(resolve_tags=True)
        except (KeyboardInterrupt, EOFError):
            sys.exit("\nVM creation cancelled. Retry with make vm-create.")
        hashed = subprocess.check_output(
            ["openssl", "passwd", "-6", "-stdin"], input=password + "\n", text=True
        ).strip()
        with (directory / "user-data").open("x") as data:
            config = render(hashed, layout, policy=policy, ssh_key=ssh_key)
            if automatic:
                config = config.replace(
                    "runcmd:",
                    """runcmd:
  - [touch, /etc/codex-sandbox/remote-launcher]
  - [bash, -ec, 'cat /etc/ssh/ssh_host_ed25519_key.pub > /dev/ttyS1']""",
                    1,
                )
            data.write(config)
        (directory / "keyboard-layout").write_text(layout + "\n")
        with (directory / "meta-data").open("x") as meta:
            meta.write(f"instance-id: sandbox-{uuid.uuid4()}\nlocal-hostname: codex-sandbox\n")

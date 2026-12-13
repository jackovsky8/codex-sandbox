"""Generate private NoCloud media inputs from a strictly selected source tree."""

import base64
import getpass
import io
import os
import pathlib
import subprocess
import sys
import tarfile
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
FILES = """Makefile compose.yaml compose.remote.yaml .env.example README.md SECURITY.md
config/catalog.json config/domains.txt sandbox/AGENTS.md sandbox/config.toml
sandbox/servicectl sandbox/settings.xml scripts/setup.sh scripts/resolve.py
scripts/scan.py tests/security.sh vm/bootstrap.sh vm/cloud-init.yaml vm/seed.py
vm/README.md vm/config.example.env vm/systemd/codex-sandbox.service
broker/server.py proxy/server.py tests/test_broker.py tests/test_proxy.py tests/test_vm.py
vm/modules/prerequisites.sh vm/modules/users.sh vm/modules/hardening.sh vm/modules/firewall.sh
vm/modules/docker.sh vm/modules/systemd.sh vm/modules/verify.sh vm/virtualbox/manage.sh
.editorconfig .gitattributes .prettierrc.json .prettierignore .taplo.toml ruff.toml
scripts/format.py tests/test_format.py tools/formatting/Dockerfile tools/formatting/.dockerignore
tools/formatting/requirements.txt tools/formatting/package.json tools/formatting/package-lock.json
tools/formatting/worker.py""".split()


for folder in ("broker", "sandbox", "proxy"):
    FILES.extend(f"{folder}/{f}" for f in ("Dockerfile", ".dockerignore"))


def bundle():
    files = [ROOT / f for f in FILES]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for path in sorted(files):
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"Expected regular source file: {path}")
            archive.add(path, arcname=str(path.relative_to(ROOT)), recursive=False)
    return buf.getvalue()


def render(password_hash):
    template = (ROOT / "vm/cloud-init.yaml").read_text()
    return template.replace("@PASSWORD_HASH@", password_hash).replace(
        "@PAYLOAD@", base64.b64encode(bundle()).decode()
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--archive"]:
        sys.stdout.buffer.write(bundle())
    else:
        os.umask(0o077)
        directory = pathlib.Path(sys.argv[1])
        if not directory.is_dir() or directory.stat().st_mode & 0o077:
            sys.exit("Use an existing private directory (mode 0700)")
        if not sys.stdin.isatty():
            sys.exit("Run in an interactive terminal")
        try:
            password = getpass.getpass("New vmadmin console password (16+ characters): ")
            if len(password) < 16 or password != getpass.getpass("Confirm password: "):
                sys.exit("Password too short or mismatch")
        except (KeyboardInterrupt, EOFError):
            sys.exit("\nVM creation cancelled. Retry with make vm-create.")
        hashed = subprocess.check_output(
            ["openssl", "passwd", "-6", "-stdin"], input=password + "\n", text=True
        ).strip()
        with (directory / "user-data").open("x") as data:
            data.write(render(hashed))
        with (directory / "meta-data").open("x") as meta:
            meta.write(f"instance-id: sandbox-{uuid.uuid4()}\nlocal-hostname: codex-sandbox\n")

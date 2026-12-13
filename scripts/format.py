"""Exchange selected UTF-8 files with a networkless formatter. No bind mounts."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

TOOLS = Path("tools/formatting")
INPUTS = (
    "Dockerfile",
    ".dockerignore",
    "requirements.txt",
    "package.json",
    "package-lock.json",
    "worker.py",
)
PRIVATE = {
    ".git",
    ".vm",
    ".docker-local",
    ".ssh",
    ".codex",
    ".aws",
    "secrets",
    "workspace",
    "home",
    "node_modules",
    ".venv",
    "__pycache__",
}
SKIP = {
    ".vm-enabled",
    ".remote-enabled",
    "approved.json",
    "candidates.json",
    "auth.json",
    "user-data",
    "meta-data",
    "network-config",
    "config.env",
}
BINARY = {".img", ".vdi", ".vmdk", ".iso", ".qcow2", ".ova", ".pem", ".key", ".p12", ".log", ".pyc"}
TEXT = {
    ".dockerignore",
    ".gitignore",
    ".prettierignore",
    ".gitattributes",
    ".editorconfig",
    ".env.example",
}


def kind(path):
    name = path.name
    if PRIVATE.intersection(path.parts) or name in SKIP or path.suffix in BINARY:
        return None
    if name.startswith(("credentials", ".vbox")) or ".local." in name or ".vbox" in name:
        return None
    if (
        name in TEXT
        or name.endswith(".example.env")
        or path.suffix in {".txt", ".service", ".java"}
    ):
        return "text"
    if name.startswith(".env") or path.suffix == ".env":
        return None
    if name == "Makefile":
        return "make"
    if name == "Dockerfile":
        return "docker"
    if name == "servicectl" or path.suffix == ".py":
        return "python"
    if path.suffix == ".sh":
        return "shell"
    if path.suffix == ".toml":
        return "toml"
    if path.suffix in {".json", ".yaml", ".yml", ".md", ".xml"}:
        return "prettier"
    return "unknown"


def sources():
    if Path(".git").exists():

        def paths(*args):
            data = subprocess.check_output(["git", "ls-files", "-z", "--exclude-standard", *args])
            return {Path(os.fsdecode(x)) for x in data.split(b"\0") if x}

        return paths("--cached", "--others") - paths("--cached", "--ignored")
    if Path("/etc/codex-sandbox/managed").is_file():
        sys.path.insert(0, str(Path.cwd()))
        from vm.seed import FILES

        return set(map(Path, FILES))
    sys.exit("Run in a Git checkout or provisioned guest")


def snapshot():
    result = {}
    for path in sorted(sources()):
        policy = kind(path)
        if not policy or not path.is_file() or path.resolve() != path.absolute():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            if policy != "unknown":
                sys.exit(f"Expected UTF-8: {path}")
            continue
        if policy == "unknown":
            print(f"No formatting policy: {path}", file=sys.stderr)
            continue
        result[str(path)] = [policy, text]
    return result


def main(mode):
    digest = hashlib.sha256()
    for name in INPUTS:
        digest.update(hashlib.sha256((TOOLS / name).read_bytes()).digest())
    image = "codex-sandbox-format:" + digest.hexdigest()[:20]
    if (
        mode == "build"
        or subprocess.run(
            ["docker", "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
    ):
        subprocess.run(
            ["docker", "build", "--platform=linux/amd64", "-t", image, str(TOOLS)], check=True
        )
    if mode == "build":
        return
    original = snapshot()

    def process(files):
        command = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--tmpfs=/tmp:mode=1777,size=256m",
            image,
            mode,
        ]
        return subprocess.check_output(command, input=json.dumps(files).encode())

    raw = process(original)
    if mode == "lint":
        return
    output = json.loads(raw)
    if output.keys() != original.keys():
        sys.exit("Unexpected files returned by formatter")
    changed = [name for name, (_, text) in original.items() if output[name] != text]
    if changed:
        again = {name: [original[name][0], text] for name, text in output.items()}
        if json.loads(process(again)) != output:
            sys.exit("Unstable formatting. No files written.")
    for name in changed:
        print(name)
    if mode == "check" and changed:
        sys.exit("Run make format")
    for name in changed:
        path = Path(name)
        if path.resolve() != path.absolute() or path.read_bytes() != original[name][1].encode():
            sys.exit(f"File changed while formatting: {name}")
        path.write_bytes(output[name].encode())
    print(f"Checked {len(original)} files, {len(changed)} changed")


if __name__ == "__main__":
    main(sys.argv[1])

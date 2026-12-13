"""Check tracked and publishable untracked files without printing secrets."""

import pathlib
import re
import subprocess
import sys

patterns = [
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    rb"(?:gh[pousr]_|github_pat_|sk-|Bearer )[A-Za-z0-9_.-]{20,}",
    rb"(?:AKIA|ASIA)[A-Z0-9]{16}",
    rb"https?://[^/\s:@]+:[^/\s@]+@",
]
if pathlib.Path(".git").exists():
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    )
elif pathlib.Path("/etc/codex-sandbox/managed").is_file():
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("seed", "vm/seed.py")
    seed = module_from_spec(spec)
    spec.loader.exec_module(seed)
    files = b"\0".join(name.encode() for name in seed.FILES)
else:
    sys.exit("Run from a Git checkout or provisioned guest")
failed = False
for raw in files.split(b"\0"):
    if not raw:
        continue
    path = pathlib.Path(raw.decode())
    if path.is_symlink() or not path.is_file():
        continue
    if (
        ".vm" in path.parts
        or ".docker-local" in path.parts
        or path.suffix in {".iso", ".img", ".vdi", ".vmdk", ".qcow2", ".ova", ".vbox"}
        or path.name in {"user-data", "meta-data", "network-config", "config.env"}
    ):
        print("Private deployment artifact:", path, file=sys.stderr)
        failed = True
        continue
    if (
        path.name.startswith(".env")
        and path.name != ".env.example"
        or path.name in {"auth.json", "approved.json", "candidates.json", "services.local.yaml"}
        or any(re.search(pattern, path.read_bytes()) for pattern in patterns)
    ):
        print("Review sensitive file:", path, file=sys.stderr)
        failed = True
sys.exit(int(failed))

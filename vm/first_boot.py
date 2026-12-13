"""Start and verify the sandbox once, using only the operator-approved image lock."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import catalog

LOCK = ROOT / "vm/images.json"


def locked_policy(resolve_tags=False):
    images = json.loads(LOCK.read_bytes())
    services = catalog.desired()
    for name, spec in services.items():
        if name not in images:
            if "@" not in spec["image"] and not resolve_tags:
                raise ValueError(f"{name}: use a pinned digest for manual VM provisioning")
            images[name] = catalog.resolve(spec["image"])
    return catalog.snapshot(services, images)


def read_lock():
    policy = locked_policy()
    raw = catalog.encode(policy)
    return raw, policy["images"], hashlib.sha256(raw).hexdigest()


def approve(resolve_tags=False, policy=None):
    if policy is None:
        policy = locked_policy(resolve_tags)
    catalog.review(policy)
    if input_to_stderr("Approve these exact VM dependencies? Type APPROVE: ") != "APPROVE":
        sys.exit("Image approval cancelled.")
    return policy


def input_to_stderr(prompt):
    print(prompt, file=sys.stderr, end="", flush=True)
    return sys.stdin.readline().strip()


def start(expected):
    raw, _, digest = read_lock()
    if digest != expected:
        sys.exit("VM image lock changed since approval. Review the installer.")
    approved = ROOT / "config/approved.json"
    if approved.exists() and json.loads(approved.read_bytes()) != json.loads(raw):
        sys.exit("Existing image approvals differ. Refusing to replace them.")
    if (ROOT / ".remote-enabled").exists():
        sys.exit("First boot requires local mode.")

    def run(*cmd):
        subprocess.run(cmd, check=True, cwd=ROOT)

    if not approved.exists():
        with approved.open("xb") as file:
            file.write(raw)
    run("make", "build")
    try:
        run("make", "restore")
        for attempt in range(30):
            try:
                run("make", "doctor")
                break
            except subprocess.CalledProcessError:
                if attempt == 29:
                    raise
                time.sleep(2)
        run("make", "vm-security-test")
        run("make", "doctor")
        (ROOT / ".vm-enabled").touch()
    except BaseException:
        run("make", "stop")
        raise
    print("Sandbox ready. Run sudo sandbox shell as the VM administrator.")


if __name__ == "__main__":
    if sys.argv[1:] == ["approve"]:
        print(hashlib.sha256(catalog.encode(approve())).hexdigest())
    elif sys.argv[1:] == ["digest"]:
        print(read_lock()[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "start":
        start(sys.argv[2])
    else:
        sys.exit("Expected approve or start DIGEST")

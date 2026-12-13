"""Operator-only catalog management. Never copied into the development container."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.catalog import (
    APPROVED,
    CONFIG,
    LOCAL,
    PENDING,
    ROOT,
    active,
    candidate,
    defaults,
    desired,
    load_snapshot,
    review,
    save,
    validate,
)


def wizard(name=None, previous=None):
    spec = dict(previous or {})

    def ask(label, key, default=""):
        old = spec.get(key, default)
        return input(f"{label} [{old}]: ").strip() or old

    if not name:
        name = input("Service name: ").strip()
    spec["image"] = ask("Image with tag or digest", "image")
    spec["port"] = int(ask("TCP port", "port"))
    spec["memory"] = ask("Memory", "memory", "512m")
    spec["user"] = ask("UID:GID", "user", "1000:1000")
    spec.pop("autostart", None)
    for key, example in (("environment", "{}"), ("command", "[]")):
        value = input(f"{key} as JSON (Enter keeps current, {example} clears): ").strip()
        if value:
            if value == example:
                spec.pop(key, None)
            else:
                spec[key] = json.loads(value)
    validate({name: spec})
    return name, spec


def staged():
    if not PENDING.exists():
        return None
    data = load_snapshot(PENDING)
    if APPROVED.exists() and data == active():
        return None
    return data


def stage(action, name):
    previous = active() if APPROVED.exists() else None
    services = desired()
    refresh = []
    if action == "resolve-images":
        refresh = list(services)
    else:
        draft = staged()
        if draft:
            previous = draft
            services = previous["services"].copy()
        if action == "image-add":
            name, spec = wizard()
            if name in services:
                raise ValueError("Service already exists")
            services[name] = spec
        elif name not in services:
            raise ValueError("Unknown service")
        elif action == "image-remove":
            if name in defaults():
                raise ValueError("Only local additions can be removed")
            del services[name]
        elif action == "image-update":
            if name not in defaults():
                _, services[name] = wizard(name, services[name])
            refresh = [name]
        else:
            raise ValueError("Unknown image command")
    data = candidate(services, previous, refresh)
    save(PENDING, data)
    review(data)
    print("Staged. Run image-approve to apply.")


def apply():
    data = staged() or candidate(desired(), active() if APPROVED.exists() else None)
    base = defaults()
    if any(data["services"].get(k) != v for k, v in base.items()):
        raise ValueError("Built-in policy changed. Run make resolve-images again.")
    review(data)
    print(
        "Applying to a running stack restarts the broker and Codex. Changed or removed service data is discarded."
    )
    if input("Type APPROVE to apply these definitions and digests: ") != "APPROVE":
        raise SystemExit("No changes applied.")
    running = subprocess.check_output(
        ["docker", "compose", "ps", "-q", "broker"], text=True
    ).strip()
    if running and APPROVED.exists() and "services" not in json.loads(APPROVED.read_bytes()):
        sys.exit(
            "This command targets a legacy local broker. For VM project requests use make approvals on the host. For a local deployment stop and rebuild its stack."
        )
    old = APPROVED.read_bytes() if APPROVED.exists() else None
    save(APPROVED, data)
    if running:
        try:
            reload_stack()
        except BaseException:
            if old:
                save(APPROVED, json.loads(old))
                reload_stack()
            raise
    local = {k: v for k, v in data["services"].items() if k not in base}
    if local or LOCAL.exists():
        save(LOCAL, {"services": local})
    PENDING.unlink(missing_ok=True)
    print("Approved." if running else "Approved. Run make start to launch the stack.")


def reload_stack():
    subprocess.run(["make", "apply-images"], check=True)
    for _ in range(30):
        if (
            subprocess.run(
                ["docker", "compose", "exec", "-T", "codex", "servicectl", "list"]
            ).returncode
            == 0
        ):
            return
        time.sleep(2)
    raise RuntimeError("The broker did not become ready")


def main(action, name=None):
    os.chdir(ROOT)
    if action == "images":
        if APPROVED.exists():
            print("Approved", file=sys.stderr)
            review(active())
        draft = staged()
        if draft:
            print("Pending", file=sys.stderr)
            review(draft)
        if not APPROVED.exists() and not PENDING.exists():
            print("No images approved or staged")
    elif action == "image-approve":
        apply()
    elif action == "prepare":
        data = active()
        if "services" not in json.loads(APPROVED.read_bytes()):
            save(APPROVED, data)
    elif action == "test-list":
        for key, spec in active()["services"].items():
            print(key, spec["port"])
    else:
        stage(action, name)


if __name__ == "__main__":
    try:
        if len(sys.argv) not in (2, 3):
            sys.exit("Expected command and optional service name")
        with Path(CONFIG / "images.local.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            main(*sys.argv[1:])
    except (ValueError, OSError, EOFError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Image operation failed: {exc}")

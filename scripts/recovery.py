"""Bounded startup for the managed rootless Compose project."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

COMPOSE = ("docker", "compose")
OFFLINE = ("up", "-d", "--no-build", "--pull", "never")
SERVICES = ("proxy", "broker", "codex")
MANAGED = r"sb-(?:tc-[a-f0-9]{32}|compose-[a-z0-9][a-z0-9_-]{0,62})"


def run(*args, timeout=10):
    return subprocess.run(
        args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL
    )


def output(*args):
    result = run(*args)
    if result.returncode:
        raise SystemExit(
            "Docker inspection failed. Check rootless Docker and Compose configuration."
        )
    return result.stdout.strip()


def inspect(service):
    cid = output(*COMPOSE, "ps", "-aq", service)
    if not cid:
        return None
    if not re.fullmatch("[0-9a-f]{12,64}", cid):
        raise SystemExit("Ambiguous Compose service identity.")
    obj = json.loads(output("docker", "container", "inspect", cid))[0]
    labels = obj["Config"]["Labels"]
    if (
        labels.get("com.docker.compose.project") != "codex-sandbox"
        or labels.get("com.docker.compose.service") != service
        or obj["Name"] != f"/codex-sandbox-{service}-1"
    ):
        raise SystemExit("Unexpected Compose container ownership.")
    return obj


def stale(obj):
    if not obj or obj["State"]["Status"] not in ("created", "exited"):
        return False
    match = re.search(r"\bnetwork ([0-9a-f]{64}) not found\b", obj["State"]["Error"])
    if not match:
        return False
    missing = match[1]
    nets = obj["NetworkSettings"]["Networks"]
    if "codex-sandbox_control" not in nets or not any(
        re.fullmatch(MANAGED, name) and data["NetworkID"] == missing for name, data in nets.items()
    ):
        return False
    current = set(output("docker", "network", "ls", "--no-trunc", "-q").split())
    absent = {name for name, data in nets.items() if data["NetworkID"] not in current}
    return (
        bool(absent)
        and all(re.fullmatch(MANAGED, name) for name in absent)
        and missing not in current
    )


def running(obj):
    return obj is not None and obj["State"]["Status"] == "running"


def report():
    services = {name: inspect(name) for name in SERVICES}
    for name, obj in services.items():
        state = obj["State"]["Status"] if obj else "missing"
        print(f"{name}: {state}", flush=True)
    return services


def restore(mode):
    # Compose can record the missing-network error only after the first start attempt.
    if mode == "ready" and all(map(running, report().values())):
        return
    subprocess.run(["python3", "scripts/images.py", "prepare"], check=True)
    up = ("up", "-d", "--build") if mode == "start" else OFFLINE
    repair = stale(inspect("broker"))
    while True:
        if repair:
            print(
                "Missing disposable network. Recreating the stopped broker with existing state.",
                flush=True,
            )
            if run(
                *COMPOSE, *OFFLINE, "--no-deps", "--force-recreate", "broker", timeout=30
            ).returncode:
                raise SystemExit(
                    "Broker recreation failed. Check local images and run make vm-diagnose."
                )
        result = run(*COMPOSE, *up, timeout=1800 if mode == "start" else 45)
        if not result.returncode:
            return
        if not repair and stale(inspect("broker")):
            repair = True
            continue
        report()
        reason = "Compose startup failed"
        for pattern, message in (
            ("no space left", "VM disk full"),
            ("network .* not found", "Missing Docker network"),
            ("no such image", "Local image missing"),
            ("address already in use", "Port conflict"),
            ("failed to solve", "Image build failed"),
        ):
            if re.search(pattern, result.stderr, re.I):
                reason = message
                break
        raise SystemExit(reason + ". Inspect the VM service journal and run make vm-diagnose.")


def available(*args, timeout):
    try:
        return run(*args, timeout=timeout).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def main(mode):
    if mode == "diagnose":
        print("Automatic restore:", "enabled" if Path(".vm-enabled").exists() else "disabled")
        print("Bubblewrap profile:", "configured" if Path(".bwrap-profile").exists() else "default")
        output("docker", "info", "--format", "{{.ServerVersion}}")
        services = report()
        if running(services["codex"]):
            installed = available(
                *COMPOSE,
                "exec",
                "-T",
                "codex",
                "test",
                "-x",
                "/opt/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell",
                timeout=8,
            )
            print("Chromium 1248:", "installed" if installed else "unavailable")
            for cache in [
                ".m2/repository",
                ".npm",
                ".cache/ms-playwright",
                ".cache/playwright-runtime",
            ]:
                exists = available(
                    *COMPOSE, "exec", "-T", "codex", "test", "-d", "/home/codex/" + cache, timeout=8
                )
                print(cache, "present" if exists else "missing")
            print("Use make browser-check for the workspace-write execution test.")
        if stale(services["broker"]):
            print("Missing disposable broker network. Run make remote to recover.")
        return
    if mode == "ready" and not Path(".vm-enabled").exists():
        raise SystemExit("Sandbox stopped. Use sudo sandbox start to explicitly resume it.")
    for i in range(12):
        if available("docker", "info", "--format", "{{.ServerVersion}}", timeout=3):
            break
        if i == 11:
            raise SystemExit("Rootless Docker unavailable. Check the user docker.service.")
        if not i:
            print("Waiting for the Docker daemon...", flush=True)
        time.sleep(2)
    if run("bash", "scripts/setup.sh").returncode:
        raise SystemExit("Rootless Docker validation failed. Run make vm-doctor.")
    if not Path("config/approved.json").is_file() or not available(
        *COMPOSE, "config", "-q", timeout=10
    ):
        raise SystemExit(
            "Missing image approvals or invalid Compose configuration. Run make vm-doctor."
        )
    restore(mode)
    for i in range(12):
        if available("make", "-s", "doctor", timeout=12):
            print("Sandbox services ready.")
            return
        if not i:
            if not all(map(running, report().values())):
                raise SystemExit("Required service stopped during startup. Run make vm-diagnose.")
            print("Waiting for the Codex CLI and broker catalog...", flush=True)
        time.sleep(2)
    report()
    raise SystemExit("Sandbox readiness failed. Run make vm-diagnose and make vm-doctor.")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except subprocess.TimeoutExpired:
        sys.exit("Sandbox startup check timed out. Run make vm-diagnose.")

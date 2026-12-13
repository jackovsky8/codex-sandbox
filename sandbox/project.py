#!/usr/bin/env python3
"""Use the real Compose parser. Send a self-contained request, never host paths."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import urllib.error

CLI = "/usr/local/lib/docker-real"
ROOT = Path("/workspace")


def snapshot(path):
    path = Path(os.path.abspath(path))
    if not path.is_relative_to(ROOT) or path.resolve(strict=True) != path:
        sys.exit("Snapshots require regular workspace paths without symlinks")
    files = {}
    size = 0
    directory = path.is_dir()
    for file in sorted(path.rglob("*")) if directory else [path]:
        if file.is_symlink():
            sys.exit("Snapshot symlink refused")
        if file.is_dir():
            continue
        name = str(file.relative_to(path)) if directory else file.name
        if (
            not file.is_file()
            or file.name.startswith(".env")
            or set(Path(name).parts) & {".ssh", ".git", ".aws", ".codex"}
        ):
            sys.exit("Use a clean project snapshot without private files")
        size += file.stat().st_size
        if size > 5 * 1024**2:
            sys.exit("Snapshot exceeds 5 MiB")
        files[name] = base64.b64encode(file.read_bytes()).decode()
    return {"files": files, "directory": directory}


def probe(model, args):
    import argparse

    parser = argparse.ArgumentParser(prog="docker compose run", allow_abbrev=False)
    parser.add_argument("--rm", action="store_true", required=True)
    parser.add_argument("--no-deps", action="store_true", required=True)
    parser.add_argument("--volume", "-v", required=True)
    parser.add_argument("--entrypoint", required=True)
    parser.add_argument("service")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    opts = parser.parse_args(args)
    if opts.entrypoint != "php" or opts.command[:1] != ["-n"]:
        sys.exit("Only php -n script probes are supported")
    service = model["services"].get(opts.service, {})
    mount = opts.volume.split(":")
    if len(mount) != 3 or mount[2] != "ro" or "image" not in service or "build" in service:
        sys.exit("Requires one read-only source directory and a prebuilt image")
    root = Path(os.path.abspath(mount[0]))
    if not root.is_relative_to(ROOT) or root.resolve(strict=True) != root or not root.is_dir():
        sys.exit("Use a workspace directory without symlinks")
    # Transfer only script sources. Never upload an entire working tree.
    files = {}
    size = 0
    for directory, dirs, names in os.walk(root):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".") and d not in ("vendor", "node_modules", "target", "build")
        ]
        for name in names:
            if name.startswith(".") or not name.endswith(".php"):
                continue
            path = Path(directory) / name
            if not path.is_file() or path.is_symlink():
                sys.exit("Unsafe script path")
            size += path.stat().st_size
            if size > 5 * 1024**2:
                sys.exit("Script snapshot exceeds 5 MiB")
            files[str(path.relative_to(root))] = base64.b64encode(path.read_bytes()).decode()
    return {
        "service": opts.service,
        "image": service["image"],
        "entrypoint": opts.entrypoint,
        "command": opts.command,
        "target": mount[1],
        "snapshot": {"files": files, "directory": True},
    }


def main(args):
    if not args or args[0] != "compose":
        os.execv(CLI, [CLI, *args])
    flags = []
    args = args[1:]
    while len(args) >= 2 and args[0] in (
        "-f",
        "--file",
        "-p",
        "--project-name",
        "--profile",
        "--env-file",
        "--project-directory",
    ):
        flags += args[:2]
        args = args[2:]
    if args and args[0] in ("config", "version", "--help"):
        os.execv(CLI, [CLI, "compose", *flags, *args])
    if not args or args[0] not in (
        "up",
        "start",
        "stop",
        "restart",
        "down",
        "ps",
        "logs",
        "run",
        "wait",
    ):
        sys.exit("Supported: compose [options] up -d/start/stop/restart/down/ps/logs/run/wait")
    op = args.pop(0)
    if op == "up":
        args = [arg for arg in args if arg not in ("-d", "--detach", "--build")]
        if any(arg.startswith("-") for arg in args):
            sys.exit("Only detached approved builds are supported")
    if op == "down" and set(args) - {"--volumes", "-v", "--remove-orphans"}:
        sys.exit("Only --volumes and --remove-orphans are supported")
    model = json.loads(
        subprocess.check_output([CLI, "compose", *flags, "config", "--format", "json"])
    )
    if op == "up":
        for service in model["services"].values():
            if "build" in service:
                build = service["build"]
                build["snapshot"] = snapshot(build.pop("context"))
            for vol in service.get("volumes", []):
                if vol["type"] == "bind":
                    if not vol.get("read_only"):
                        sys.exit("Writable bind mounts are forbidden")
                    vol["snapshot"] = snapshot(vol.pop("source"))
    data = {"action": op, "project": model["name"], "targets": args}
    if op == "down":
        data.update(
            targets=[],
            volumes=bool({"--volumes", "-v"} & set(args)),
            orphans="--remove-orphans" in args,
        )
    if op == "up":
        data["model"] = model
    if op == "run":
        data = {"action": op, "project": model["name"], "probe": probe(model, args)}
    req = urllib.request.Request(
        "http://broker:2375/projects",
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        if op == "wait":
            instance = None
            for _ in range(900):
                with urllib.request.urlopen(req, timeout=10) as response:
                    state = json.load(response)
                if instance and state["id"] != instance:
                    sys.exit("Service instance replaced while waiting")
                instance = state["id"]
                if state["exit"] is not None:
                    sys.exit(state["exit"])
                time.sleep(1)
            sys.exit("Timed out waiting for service")
        with urllib.request.urlopen(req, timeout=3600) as response:
            result = json.load(response)
            if op == "run":
                if (
                    not isinstance(result, dict)
                    or not all(isinstance(result.get(k), str) for k in ("stdout", "stderr"))
                    or type(result.get("exit")) != int
                ):
                    sys.exit("Invalid broker run response. Upgrade the sandbox with make remote.")
                sys.stdout.write(result["stdout"])
                sys.stderr.write(result["stderr"])
                sys.exit(result["exit"])
            print(result["message"])
    except urllib.error.HTTPError as error:
        sys.exit(json.load(error)["message"])


if __name__ == "__main__":
    main(sys.argv[1:])

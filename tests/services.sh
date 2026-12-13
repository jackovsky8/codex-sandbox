#!/usr/bin/env bash
set -euo pipefail
run() { docker compose exec -T codex "$@"; }
services=$(python3 scripts/images.py test-list)
while read -r service port <&3; do
    run servicectl start "$service"
    docker inspect "codex-sandbox-dep-$service" --format '{{json .HostConfig}}' | python3 -c 'import json,sys; c=json.load(sys.stdin); assert not c["Privileged"] and not c.get("Binds") and not c.get("PortBindings") and c["CapDrop"]==["ALL"] and c["Memory"]>0 and c["PidsLimit"]>0'
    if ! run python3 - "$service" "$port" <<'PYTHON'; then
import json, socket, sys, time, urllib.request

name, port = sys.argv[1:]
started = time.monotonic()
deadline = started + (900 if name == "keycloak" else 180)
progress = started + 30
while True:
    try:
        with socket.create_connection((name, int(port)), 2):
            break
    except OSError as exc:
        with urllib.request.urlopen(f"http://broker:8080/containers/{name}", timeout=10) as response:
            state = json.load(response)["status"]
        if state != "running" or time.monotonic() >= deadline:
            raise SystemExit(f"Service not ready: {name} ({state}, {exc})")
        if time.monotonic() >= progress:
            print(f"Waiting for {name} on port {port} ({int(time.monotonic()-started)}s)", flush=True)
            progress += 30
        time.sleep(2)
PYTHON
        docker inspect "codex-sandbox-dep-$service" --format 'Exit code {{.State.ExitCode}}, OOM killed {{.State.OOMKilled}}' >&2
        exit 1
    fi
    run servicectl stop "$service"
done 3<<<"$services"

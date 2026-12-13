#!/usr/bin/env bash
set -euo pipefail
# Pairing can lag behind the local socket while the account enrolls.
echo 'Waiting for ChatGPT Remote enrollment...'
for attempt in {1..20}; do
    if output=$(timeout --foreground -k 2 10 docker compose exec -T codex codex remote-control pair 2>&1); then
        printf '%s\n' "$output"
        exit 0
    else
        status=$?
    fi
    case "$output" in
    *"unavailable until enrollment completes"* | *"failed to connect to "*"app-server-control.sock"*)
        if ((attempt < 20)); then
            sleep 2
            continue
        fi
        ;;
    esac
    printf '%s\n' "$output" >&2
    echo 'Pairing failed. Check proxy access and account eligibility, then retry make remote-pair on the host.' >&2
    exit "$status"
done

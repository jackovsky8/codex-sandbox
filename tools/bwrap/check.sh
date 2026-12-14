#!/usr/bin/env bash
# Offline by default. Only enable/disable recreate the managed Codex container.
set -Eeu -o pipefail
cd "$(dirname "$0")/../.."
[[ $(id -u) != 0 && $(uname -m) == x86_64 ]]
runtime=/run/user/$(id -u)
export DOCKER_SOCKET="$runtime/docker.sock"
export DOCKER_HOST="unix://$DOCKER_SOCKET"
unset DOCKER_CONTEXT
docker info --format '{{json .SecurityOptions}}' | grep -q rootless
action=${1:-check}
base=(-f compose.yaml)
if [[ -f .remote-enabled ]]; then base+=(-f compose.remote.yaml); fi
recreate() {
    docker compose "${base[@]}" "$@" up -d --no-deps --force-recreate --no-build --pull never codex
}
restore() {
    rm -f .bwrap-profile
    recreate
}
verify() {
    docker compose "${base[@]}" exec -T codex python3 -I /opt/workspace.py probe
    if [[ -f .remote-enabled ]]; then
        for _ in {1..30}; do
            if docker compose "${base[@]}" exec -T codex test -S /home/codex/.codex/app-server-control/app-server-control.sock; then return; fi
            sleep 1
        done
        echo 'Remote app-server unavailable' >&2
        return 1
    fi
}
case "$action" in
disable)
    restore
    echo 'Codex restored to Docker default seccomp.'
    exit
    ;;
enable)
    if [[ -f .bwrap-profile ]]; then
        verify
        echo 'Bubblewrap profile already enabled.'
        exit
    fi
    ;;
check) ;;
*) exit 2 ;;
esac
cid=$(docker compose -f compose.yaml ps -q codex)
[[ $cid =~ ^[0-9a-f]{64}$ ]]
image=$(docker inspect --format '{{.Image}}' "$cid")
[[ $image =~ ^sha256:[0-9a-f]{64}$ ]]
file=$(find "$runtime" -path "*/$cid/config.json" -print -quit)
[[ -r $file ]] || {
    echo "Missing readable runtime OCI configuration" >&2
    exit 1
}
umask 077
profile=$(mktemp .bwrap-profile.XXXXXXXX)
trap 'rm -f -- "$profile"' EXIT
python3 - "$file" >"$profile" <<'PY'
import json, sys
with open(sys.argv[1]) as source:
    policy = json.load(source)["linux"]["seccomp"]
if policy["defaultAction"] != "SCMP_ACT_ERRNO":
    raise SystemExit("Expected a deny-by-default base profile")
with open("tools/bwrap/extra-rules.json") as source:
    for rule in json.load(source):
        if rule not in policy["syscalls"]:
            policy["syscalls"].append(rule)
print(json.dumps(policy))
PY
docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges:true --security-opt seccomp="$PWD/$profile" \
    --user 1000:1000 --pids-limit 64 --memory 512m \
    --init --volume /home/codex --volume /workspace --env BWRAP_DISPOSABLE=1 \
    --tmpfs /run/test-tmp:exec,mode=700,uid=1000,gid=1000,size=32m \
    --mount type=volume,target=/trust,readonly --tmpfs /tmp:mode=1777,size=64m \
    --entrypoint /usr/bin/python3 -i "$image" -I - <tools/bwrap/probe.py
if [[ $action == enable ]]; then
    rollback() {
        echo 'Bubblewrap activation failed. Restoring the default profile.' >&2
        restore
    }
    trap 'rollback' ERR
    mv -T "$profile" .bwrap-profile
    recreate -f compose.bwrap.yaml
    verify
    trap - ERR
    echo 'Bubblewrap enabled for Codex only.'
fi

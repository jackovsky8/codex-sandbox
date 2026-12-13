#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v docker >/dev/null
command -v python3 >/dev/null
socket=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/docker.sock
[[ "${DOCKER_SOCKET:-$socket}" == "$socket" && "${DOCKER_HOST:-unix://$socket}" == "unix://$socket" ]] || {
    echo "Docker socket override rejected" >&2
    exit 1
}
[[ -S $socket ]] || {
    echo 'Dedicated rootless Docker socket not found' >&2
    exit 1
}
export DOCKER_HOST="unix://$socket"
unset DOCKER_CONTEXT
[[ $(id -u) != 0 ]]
docker info --format '{{json .SecurityOptions}}' | grep -q rootless || {
    echo 'Rootless required'
    exit 1
}
[[ $(docker info --format '{{.CgroupVersion}} {{.CgroupDriver}}') == '2 systemd' ]] || {
    echo 'cgroup v2 and systemd required'
    exit 1
}
python3 - "$(docker version --format '{{.Server.Version}}')" <<'PY'
import sys,re
v=re.match(r'(\d+)\.(\d+)',sys.argv[1]); assert v and int(v[1])>=28,'Docker Engine 28+ required'
PY
docker compose version
[[ ! -L "$socket" && -O "$socket" ]] || {
    echo 'Unexpected socket ownership or symlink' >&2
    exit 1
}
umask 077
if [[ ! -f .env ]]; then cp .env.example .env; fi
if grep -Eq '^[[:space:]]*(export +)?DOCKER_SOCKET=' .env; then
    echo 'Remove DOCKER_SOCKET from .env. Make derives it from the rootless runtime directory.' >&2
    exit 1
fi
printf 'Using rootless daemon at %s\n' "$socket"
if [[ ! -f config/approved.json ]]; then echo 'Run make resolve-images, inspect config/candidates.json, then make approve-images'; fi

#!/usr/bin/env bash
set -euo pipefail
[[ -f /etc/codex-sandbox/managed && $(id -un) == sandbox ]] || {
    echo 'Run as sandbox on the managed guest'
    exit 1
}
[[ $(id -Gn) == sandbox ]]
[[ $(systemctl is-enabled docker.service 2>/dev/null || true) == masked ]]
[[ $(loginctl show-user sandbox -p Linger --value) == yes ]]
systemctl is-active --quiet codex-firewall.service
systemctl --user is-active --quiet docker.service
systemctl --user is-enabled --quiet codex-sandbox.service
make setup
if [[ $1 == vm-security-test ]]; then
    make doctor
    python3 - <<'PY'
import socket
for host in ('10.0.2.2','192.168.1.1','172.16.0.1','169.254.169.254','100.100.100.200','fd00::1'):
    try:
        socket.create_connection((host,443), timeout=2).close()
    except OSError:
        continue
    raise SystemExit('Unexpected connectivity to '+host)
with socket.create_connection(('download.docker.com',443),timeout=10):
    pass
PY
    make security-test
fi
echo 'VM checks passed'

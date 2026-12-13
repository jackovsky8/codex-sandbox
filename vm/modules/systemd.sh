install -D -m 644 vm/systemd/codex-sandbox.service /etc/systemd/user/codex-sandbox.service
as_user systemctl --user daemon-reload
as_user systemctl --user enable codex-sandbox.service
cat >/usr/local/bin/sandbox <<'SCRIPT'
#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run sudo sandbox COMMAND'; exit 1; }
if [[ -f /etc/codex-sandbox/first-boot-pending ]]; then
    echo 'First boot incomplete. Check cloud-init status --long and /var/log/cloud-init-output.log.' >&2
    exit 1
fi
case "${1:-status}" in
    docker-review|network-review)
        [[ $# == 1 ]] || exit 2
        uid=$(id -u sandbox)
        cd /opt/codex-sandbox
        cmd=(proxy python /app/network.py)
        if [[ $1 == docker-review ]]; then cmd=(broker python /app/approvals.py review-json); fi
        exec runuser -u sandbox -- env -i HOME=/home/sandbox PATH=/usr/local/bin:/usr/bin:/bin \
            DOCKER_HOST="unix:///run/user/$uid/docker.sock" DOCKER_SOCKET="/run/user/$uid/docker.sock" \
            docker compose -f compose.yaml exec -T "${cmd[@]}"
        ;;
    proxy-auth-github|proxy-auth-github-list|proxy-auth-github-remove|proxy-auth-add|proxy-auth-list|proxy-auth-remove)
        [[ $# == 1 ]] || exit 2
        uid=$(id -u sandbox)
        cd /opt/codex-sandbox
        flags=()
        if [[ $1 == proxy-auth-github ]]; then flags=(-T); fi
        exec runuser -u sandbox -- env -i HOME=/home/sandbox PATH=/usr/local/bin:/usr/bin:/bin \
            DOCKER_HOST="unix:///run/user/$uid/docker.sock" DOCKER_SOCKET="/run/user/$uid/docker.sock" \
            docker compose -f compose.yaml run "${flags[@]}" --rm --no-deps --pull never proxy-auth "${1#proxy-auth-}"
        ;;
    approvals|policies|audit|approval-show|approve|reject|revoke)
        case "$1" in
            approvals|policies|audit) [[ $# == 1 ]] || exit 2 ;;
            *) [[ $# == 2 && $2 =~ ^[0-9a-f]{12,64}$ ]] || exit 2 ;;
        esac
        uid=$(id -u sandbox)
        cd /opt/codex-sandbox
        exec runuser -u sandbox -- env -i HOME=/home/sandbox PATH=/usr/local/bin:/usr/bin:/bin \
            DOCKER_HOST="unix:///run/user/$uid/docker.sock" DOCKER_SOCKET="/run/user/$uid/docker.sock" \
            docker compose -f compose.yaml exec broker python /app/approvals.py "$@"
        ;;
esac
case "${1:-status}" in
    shell|status|start|stop|login|logout|codex|doctor|remote-start|remote-stop|remote-status|remote-pair) ;;
    images|image-add|image-approve) [[ $# == 1 ]] || exit 2 ;;
    image-update|image-remove) [[ $# == 2 && $2 =~ ^[a-z][a-z0-9-]{0,31}$ ]] || { echo "Provide a service name"; exit 2; } ;;
    *) echo 'Unknown sandbox command' >&2; exit 1 ;;
esac
case "${1:-status}" in
    remote-*) set -- "stack-$1" ;;
esac
uid=$(id -u sandbox)
exec runuser -u sandbox -- env -i NAME="${2:-}" HOME=/home/sandbox USER=sandbox LOGNAME=sandbox TERM="${TERM:-linux}" \
    PATH=/usr/local/bin:/usr/bin:/bin XDG_RUNTIME_DIR="/run/user/$uid" \
    DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" make -C /opt/codex-sandbox "${1:-status}"
SCRIPT
chmod 755 /usr/local/bin/sandbox

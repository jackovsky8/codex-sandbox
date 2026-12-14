#!/bin/bash
# Installed from the trusted installer, never from the sandbox user's checkout.
set -euo pipefail
helper=/usr/local/bin/codex-remote
marker=/etc/codex-sandbox
[[ -f $marker/managed ]] || {
    echo 'Missing managed VM marker.' >&2
    exit 1
}
pending=$marker/first-boot-pending
if [[ $1 == install && $EUID == 0 ]]; then
    if [[ ! -e $marker/review-v10 || -f $pending ]]; then
        update=$(dirname "$(dirname "$(realpath "$0")")")
        cd "$update"
        dest=/opt/codex-sandbox
        uid=$(id -u sandbox)
        runtime=/run/user/$uid
        as_user() {
            runuser -u sandbox -- env -i HOME=/home/sandbox USER=sandbox LOGNAME=sandbox \
                PATH=/usr/local/bin:/usr/bin:/bin XDG_RUNTIME_DIR="$runtime" \
                DBUS_SESSION_BUS_ADDRESS="unix:path=$runtime/bus" \
                DOCKER_HOST="unix://$runtime/docker.sock" DOCKER_SOCKET="$runtime/docker.sock" "$@"
        }
        if [[ -f $pending ]]; then
            grep -q '^Service not ready: keycloak' /var/log/cloud-init-output.log || {
                echo 'Inspect /var/log/cloud-init-output.log before retrying the original installer.' >&2
                exit 1
            }
            approval=$(<"$pending")
            [[ $approval =~ ^[0-9a-f]{64}$ && $approval == "$(python3 /root/provision/vm/first_boot.py digest)" ]] || exit 1
        fi
        # The original VM image lock and local service overrides belong to this guest.
        python3 vm/seed.py --archive | as_user tar xzf - -C "$dest" --no-same-owner --exclude=vm/images.json
        # Only previously shipped QA files, removed as the deployment owner.
        as_user bash -ec 'cd /opt/codex-sandbox
            rm -f .editorconfig .gitattributes .prettierrc.json .prettierignore .taplo.toml ruff.toml \
                scripts/scan.py scripts/format.py tests/test_format.py \
                tools/formatting/{Dockerfile,.dockerignore,requirements.txt,package.json,package-lock.json,worker.py}'
        source vm/modules/systemd.sh
        if [[ -f $pending ]]; then
            echo 'Retrying first boot with core isolation checks only.'
            as_user python3 "$dest/vm/first_boot.py" start "$approval"
            rm "$pending"
        else
            as_user make -C "$dest" start
            as_user make -C "$dest" security-test
        fi
        touch "$marker/review-v10"
    fi
    install -o root -g root -m 755 "$0" "$helper"
    rule=$(mktemp)
    trap 'rm -f "$rule"' EXIT
    for action in remote remote-status remote-stop remote-pair workspace-list workspace-select workspace-status vm-bwrap-enable vm-bwrap-disable; do
        echo "vmadmin ALL=(sandbox) NOPASSWD: $helper $action"
    done >"$rule"
    for action in shell docker-review network-review policies audit proxy-auth-add proxy-auth-list proxy-auth-remove proxy-auth-github proxy-auth-github-list proxy-auth-github-remove; do
        echo "vmadmin ALL=(root) NOPASSWD: /usr/local/bin/sandbox $action"
    done >>"$rule"
    for action in approval-show approve reject revoke; do
        echo "vmadmin ALL=(root) NOPASSWD: /usr/local/bin/sandbox $action *"
    done >>"$rule"
    visudo -cf "$rule"
    install -o root -g root -m 440 "$rule" /etc/sudoers.d/codex-remote
    if [[ -f /etc/profile.d/codex-sandbox.sh ]]; then
        sed -i 's/Enter your sudo password when prompted. //g' /etc/profile.d/codex-sandbox.sh
    fi
    touch "$marker/remote-launcher" "$marker/launcher-v4"
    exit 0
fi
[[ ! -e $pending && $(id -un) == sandbox && $# == 1 ]]
export HOME=/home/sandbox XDG_RUNTIME_DIR="/run/user/$EUID"
export DOCKER_SOCKET="$XDG_RUNTIME_DIR/docker.sock"
export DOCKER_HOST="unix://$DOCKER_SOCKET"
unset DOCKER_CONTEXT
cd /opt/codex-sandbox
exec 9>"$XDG_RUNTIME_DIR/codex-launch.lock"
flock -n 9 || {
    echo 'Another launcher is active.' >&2
    exit 1
}
# Older guests use the original names for direct Compose commands.
prefix=remote
if grep -q '^stack-remote-start:' Makefile; then prefix=stack-remote; fi
stack() { make -s "$prefix-$1"; }
workspace() { docker compose exec -T codex python3 -I /opt/workspace.py "$1"; }
case "$1" in
vm-bwrap-enable | vm-bwrap-disable)
    exec bash tools/bwrap/check.sh "${1#vm-bwrap-}"
    ;;
workspace-list | workspace-status)
    workspace "${1#workspace-}"
    exit
    ;;
workspace-select)
    workspace select
    docker compose restart codex
    workspace status
    exit
    ;;
remote-status)
    make -s status
    stack status
    exit
    ;;
remote-stop)
    if [[ -f .remote-enabled ]]; then stack stop; fi
    exit 0
    ;;
remote-pair | remote) ;;
*) exit 2 ;;
esac
echo 'Waiting for rootless Docker and the sandbox...'
if [[ ! -f .vm-enabled ]]; then
    echo 'Sandbox stopped. Use sudo sandbox start to explicitly resume it.' >&2
    exit 1
fi
# Keep the check in the SSH foreground group. Compose can otherwise stop
# the whole timeout group while probing the terminal, including its timer.
for i in {1..12}; do
    if diagnostic=$(timeout --foreground -k 3 15 make -s doctor </dev/null 9>&- 2>&1); then
        break
    else
        status=$?
    fi
    echo "Sandbox check $i/12 failed (exit $status)." >&2
    if ((i == 12)); then
        printf '%s\n' "$diagnostic" >&2
        echo 'Run make vm-ssh and then sudo sandbox doctor for details.' >&2
        exit 1
    fi
    sleep 2
done
if [[ $1 == remote-pair ]]; then
    stack pair
    touch "$HOME/.remote-pair-issued"
    exit 0
fi
if workspace changed; then
    echo 'Refreshing the selected checkout.'
    docker compose restart codex
fi
if ! docker compose exec -T codex codex login status; then
    make -s login
    docker compose exec -T codex codex login status
    rm -f "$HOME/.remote-pair-issued"
fi
if ! stack status >/dev/null 2>&1; then
    stack start
    for i in {1..15}; do
        if stack status >/dev/null 2>&1; then break; fi
        sleep 2
    done
fi
stack status
if [[ ! -f $HOME/.remote-pair-issued ]]; then
    stack pair
    touch "$HOME/.remote-pair-issued"
fi
workspace status || echo 'Workspace diagnostics unavailable.' >&2
echo 'Remote process running. Open ChatGPT Remote and select this sandbox. Use make remote-pair for another code.'

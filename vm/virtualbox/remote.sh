# Sourced after the VM identity, SSH port and loopback forwarding rule are checked.
action=$1
if grep -Eq '^VMState="(poweroff|aborted)"$' <<<"$info"; then
    if [[ $action != remote ]]; then
        echo 'VM powered off. Run make remote to start it.'
        exit 1
    fi
    vbox startvm "$id" --type headless
elif ! grep -Fxq 'VMState="running"' <<<"$info"; then
    echo 'VM is not running or powered off. Inspect make vm-status.' >&2
    exit 1
fi
echo "Waiting for SSH on $VM_NAME..."
deadline=$((SECONDS + 900))
if [[ $action != remote ]]; then deadline=$((SECONDS + 15)); fi
strict=yes
if [[ ! -s $state/known_hosts ]]; then
    if [[ -f $state/launcher-key.pub ]]; then
        # The guest writes only its public host key to the private COM2 file.
        until [[ -s $state/host-key.serial ]] && grep -q '^ssh-ed25519 ' "$state/host-key.serial"; do
            ((SECONDS < deadline)) || {
                echo 'No SSH host key received on COM2. Check the VM console.' >&2
                exit 1
            }
            sleep 2
        done
        read -r kind key _ <"$state/host-key.serial"
        [[ $kind == ssh-ed25519 && $key =~ ^[a-zA-Z0-9+/]+=*$ ]]
        ssh-keygen -lf - <<<"$kind $key" >/dev/null
        printf '[127.0.0.1]:%s %s %s\n' "$port" "$kind" "$key" >"$state/known_hosts"
    else
        echo 'Verify this first connection in the guest console with ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub'
        strict=ask
    fi
fi
until ssh-keyscan -T 3 -t ed25519 -p "$port" 127.0.0.1 2>/dev/null | grep -q ssh-ed25519; do
    ((SECONDS < deadline)) || {
        echo 'SSH unavailable. Check the VM console and cloud-init log.' >&2
        exit 1
    }
    sleep 3
done
connection=(-F /dev/null -o ConnectTimeout=10 -o IdentitiesOnly=yes
    -o PreferredAuthentications=publickey -o ForwardAgent=no -o ClearAllForwardings=yes
    -o UserKnownHostsFile="$state/known_hosts" -o HostKeyAlgorithms=ssh-ed25519
    -i "${VM_SSH_PUBLIC_KEY%.pub}" -p "$port" vmadmin@127.0.0.1)
echo 'Waiting for provisioning...'
check=''
if [[ $action == remote ]]; then
    check='if ! test -x /usr/local/bin/codex-remote || ! test -f /etc/codex-sandbox/launcher-v4 || ! test -f /etc/codex-sandbox/review-v19 || test -f /etc/codex-sandbox/first-boot-pending; then exit 42; fi'
fi
status=0
ssh -T -o StrictHostKeyChecking="$strict" "${connection[@]}" "
    timeout 3600 cloud-init status --wait --long || {
        if test \$? -eq 124 || ! test -e /etc/codex-sandbox/managed; then
            echo 'Provisioning failed or timed out. Inspect /var/log/cloud-init-output.log.'
            exit 1
        fi
        echo 'Checking for a recoverable installation.'
    }
    $check" </dev/null || status=$?
if [[ $status == 42 && $action == remote ]]; then
    echo 'Updating the managed sandbox. The workspace and login are preserved.'
    python3 "$root/vm/seed.py" --ssh-archive | python3 scripts/vm_auth.py "$state" archive ssh -T -o StrictHostKeyChecking=yes "${connection[@]}"
elif ((status)); then
    exit "$status"
fi
if [[ $action == remote && -s $state/machine-id ]]; then
    if [[ ! -s $state/browser/known_hosts ]]; then
        echo 'Provisioning the isolated browser worker...'
        VM_BROWSER_SSH_PORT="${VM_BROWSER_SSH_PORT:-2298}" bash vm/virtualbox/browser.sh "$state" >"$state/browser-setup.log" 2>&1 || echo 'Browser worker unavailable. See browser-setup.log.' >&2
    fi
    relay=(python3 vm/virtualbox/relay.py "$state" "${VM_BROWSER_SSH_PORT:-2298}" "${connection[@]}")
    if systemctl --user is-active --quiet default.target; then
        unit="codex-browser-$id"
        if ! systemctl --user is-active --quiet "$unit"; then
            systemd-run --user --quiet --collect --unit="$unit" --working-directory="$root" --property="StandardOutput=append:$state/browser-relay.log" --property="StandardError=inherit" "${relay[@]}"
        fi
    else
        nohup "${relay[@]}" </dev/null >"$state/browser-relay.log" 2>&1 &
    fi
fi
exec ssh -tt -o StrictHostKeyChecking=yes "${connection[@]}" "exec sudo -n -H -u sandbox /usr/local/bin/codex-remote $action"

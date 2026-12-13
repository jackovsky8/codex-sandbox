# Sourced after the VM identity, SSH port and loopback forwarding rule are checked.
action=$1
if grep -Fxq 'VMState="poweroff"' <<<"$info"; then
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
# Only a fixed command is executed. No login profile or interactive guest shell.
install=''
if [[ $action == remote ]]; then
    payload=$(python3 "$root/vm/seed.py" --ssh-archive | base64 -w0)
    if ((${#payload} > 125000)); then
        echo 'Installer exceeds the SSH command size limit. Use the manual upgrade in vm/README.md.' >&2
        exit 1
    fi
    install="if ! test -x /usr/local/bin/codex-remote || ! test -f /etc/codex-sandbox/launcher-v3 || ! test -f /etc/codex-sandbox/probes-v1 || test -f /etc/codex-sandbox/first-boot-pending; then
        echo 'Enter the vmadmin sudo password to upgrade the sandbox. Remote updates may recreate the Codex container. Sandbox upgrades rebuild containers and retain your workspace.'
        sudo bash -ec 'umask 077; d=\$(mktemp -d); trap \"rm -rf -- \$d\" EXIT; cd \"\$d\"; umask 022; echo $payload | base64 -d | tar xJf -; bash \"\$d/vm/remote.sh\" install'
    fi"
fi
exec ssh -tt -F /dev/null -o ConnectTimeout=10 -o IdentitiesOnly=yes \
    -o PreferredAuthentications=publickey -o ForwardAgent=no -o ClearAllForwardings=yes \
    -o StrictHostKeyChecking="$strict" -o UserKnownHostsFile="$state/known_hosts" \
    -o HostKeyAlgorithms=ssh-ed25519 -i "${VM_SSH_PUBLIC_KEY%.pub}" -p "$port" vmadmin@127.0.0.1 "
    set -e
    echo 'Waiting for provisioning...'
    timeout 3600 cloud-init status --wait --long || {
        if test \$? -eq 124 || ! test -e /etc/codex-sandbox/managed; then
            echo 'Provisioning failed or timed out. Use make vm-ssh and inspect /var/log/cloud-init-output.log. See vm/README.md for recovery.'
            exit 1
        fi
        echo 'Checking for a recoverable installation.'
    }
    $install
    exec sudo -n -H -u sandbox /usr/local/bin/codex-remote $action"

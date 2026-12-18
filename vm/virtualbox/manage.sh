#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
root=$PWD
source vm/config.example.env
if [[ -f vm/config.env ]]; then source vm/config.env; fi
[[ $VM_NAME =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]]
for n in "$VM_CPUS" "$VM_MEMORY_MB" "$VM_DISK_GB"; do [[ $n =~ ^[1-9][0-9]{0,5}$ ]]; done
((VM_CPUS >= 2 && VM_MEMORY_MB >= 8192 && VM_DISK_GB >= 40))
if [[ -n $VM_SSH_PUBLIC_KEY || $1 == *remote* || $1 == ssh ]]; then
    [[ $VM_SSH_PORT =~ ^[1-9][0-9]{3,4}$ ]] && ((VM_SSH_PORT >= 1024 && VM_SSH_PORT <= 65535)) || {
        echo 'VM_SSH_PORT must be 1024–65535' >&2
        exit 1
    }
fi
state="$root/.vm/$VM_NAME"
[[ ! -L $root/.vm && ! -L $state ]] || {
    echo 'VM storage cannot be a symlink'
    exit 1
}
vbox() { VBoxManage "$@"; }
[[ $EUID != 0 ]] || {
    echo 'Run VirtualBox as your desktop user.' >&2
    exit 1
}
automatic=false
case "$1" in
remote | remote-status | remote-stop | remote-pair | workspace-list | workspace-select | workspace-status | vm-diagnose | browser-check | vm-bwrap-enable | vm-bwrap-disable | vm-rotate-password | proxy-requests | proxy-approve | proxy-reject | proxy-allowed | proxy-revoke | proxy-audit | approvals | approvals-export | approvals-import | approvals-diff | approval-show | approve | reject | policies | revoke | audit | proxy-auth-github | proxy-auth-github-list | proxy-auth-github-remove | proxy-auth-add | proxy-auth-list | proxy-auth-remove)
    command -v ssh >/dev/null
    command -v ssh-keygen >/dev/null
    if [[ $1 == remote && ! -e $state ]]; then
        bash "$root/vm/virtualbox/manage.sh" create-remote
    fi
    if [[ -f $state/launcher-key.pub ]]; then VM_SSH_PUBLIC_KEY="$state/launcher-key.pub"; fi
    ;;
create-remote)
    automatic=true
    set -- create
    VM_SSH_PUBLIC_KEY=generated
    ;;
ssh)
    if [[ -f $state/launcher-key.pub ]]; then VM_SSH_PUBLIC_KEY="$state/launcher-key.pub"; fi
    ;;
esac
# Older versions created an empty directory before prompting for a password.
if [[ ! -e $state/machine-id && ! -L $state/machine-id ]]; then
    case "$1" in
    create) rmdir -- "$state" 2>/dev/null || true ;;
    destroy)
        if [[ ! -e $state ]] || rmdir -- "$state" 2>/dev/null; then
            echo "No VM data remains in $state"
            exit 0
        fi
        echo "Missing machine-id. Preserving incomplete VM data in $state. Inspect it before moving it aside." >&2
        exit 1
        ;;
    *)
        echo "No machine-id for $VM_NAME. Run make vm-create to provision it." >&2
        exit 1
        ;;
    esac
fi
if [[ $1 == create ]]; then
    for cmd in VBoxManage qemu-img genisoimage python3 openssl gpgv curl; do command -v "$cmd" >/dev/null; done
    [[ -c /dev/vboxdrv ]] || {
        echo 'VirtualBox kernel driver unavailable (/dev/vboxdrv).' >&2
        exit 1
    }
    [[ ! -e $state ]] || {
        echo "Existing state: $state" >&2
        exit 1
    }
    if vbox showvminfo "$VM_NAME" &>/dev/null; then
        echo 'Name already in use'
        exit 1
    fi
    mkdir -p "$root/.vm"
    staging=$(mktemp -d "$root/.vm/.$VM_NAME.XXXXXXXX")
    trap 'rm -rf -- "$staging"' EXIT
    mode=()
    if $automatic; then
        ssh-keygen -q -t ed25519 -N '' -C codex-launcher -f "$staging/launcher-key"
        VM_SSH_PUBLIC_KEY="$staging/launcher-key.pub"
        mode=(--remote)
    fi
    VM_SSH_PUBLIC_KEY="$VM_SSH_PUBLIC_KEY" VM_KEYBOARD_LAYOUT="$VM_KEYBOARD_LAYOUT" python3 "$root/vm/seed.py" "$staging" "${mode[@]}"
    cd "$staging"
    genisoimage -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data
    base=https://cloud-images.ubuntu.com/releases/resolute/release
    image=ubuntu-26.04-server-cloudimg-amd64.img
    fetch() { curl --fail --location --proto '=https' --retry 3 -o "$1" "$base/$1"; }
    fetch SHA256SUMS
    fetch SHA256SUMS.gpg
    gpgv --keyring /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg SHA256SUMS.gpg SHA256SUMS
    fetch "$image"
    awk -v file="$image" '$2=="*"file || $2==file {print $1"  "file}' SHA256SUMS | sha256sum --check -
    qemu-img convert -f qcow2 -O vdi "$image" disk.vdi
    mv -T -- "$staging" "$state"
    trap - EXIT
    cd "$state"
    vbox modifymedium disk "$state/disk.vdi" --resize "$((VM_DISK_GB * 1024))"
    id=$(cat /proc/sys/kernel/random/uuid)
    vbox createvm --name "$VM_NAME" --uuid "$id" --basefolder "$state/machines" --ostype Ubuntu_64 --register
    echo "$id" >machine-id
    vbox modifyvm "$id" --cpus "$VM_CPUS" --memory "$VM_MEMORY_MB" \
        --nic1 nat --nat-localhostreachable1 off --nat-dns-proxy1 on \
        --ioapic on --rtc-use-utc on --boot1 disk --boot2 none --boot3 none --boot4 none \
        --usb-ohci off --usb-ehci off --usb-xhci off --clipboard-mode disabled \
        --drag-and-drop disabled --graphicscontroller vmsvga --vram 32
    if [[ -n $VM_SSH_PUBLIC_KEY ]]; then
        vbox modifyvm "$id" --natpf1 "sandbox-ssh,tcp,127.0.0.1,$VM_SSH_PORT,,22"
        printf '%s\n' "$VM_SSH_PORT" >ssh-port
    fi
    vbox storagectl "$id" --name SATA --add sata --controller IntelAhci
    vbox storageattach "$id" --storagectl SATA --port 0 --type hdd --medium "$state/disk.vdi"
    vbox storageattach "$id" --storagectl SATA --port 1 --type dvddrive --medium "$state/seed.iso"
    if $automatic; then
        vbox modifyvm "$id" --uart2 0x2F8 3 --uartmode2 file "$state/host-key.serial"
        vbox startvm "$id" --type headless
        exit 0
    fi
    vbox startvm "$id" --type separate
    echo 'Log in as vmadmin. The shell waits for cloud-init, then prompts for your sudo password to enter the sandbox.'
    if [[ -n $VM_SSH_PUBLIC_KEY ]]; then
        echo "After cloud-init finishes, run make vm-ssh on the host (127.0.0.1:$VM_SSH_PORT)."
    fi
    exit 0
fi
id=$(cat "$state/machine-id")
[[ $id =~ ^[a-f0-9-]{36}$ ]]
[[ -f $state/machines/$VM_NAME/$VM_NAME.vbox ]] || {
    echo 'Unexpected VM directory'
    exit 1
}
info=$(vbox showvminfo "$id" --machinereadable)
grep -Fxq "name=\"$VM_NAME\"" <<<"$info"
case "$1" in
ssh | remote | remote-status | remote-stop | remote-pair | workspace-list | workspace-select | workspace-status | vm-diagnose | browser-check | vm-bwrap-enable | vm-bwrap-disable | vm-rotate-password | proxy-requests | proxy-approve | proxy-reject | proxy-allowed | proxy-revoke | proxy-audit | approvals | approvals-export | approvals-import | approvals-diff | approval-show | approve | reject | policies | revoke | audit | proxy-auth-github | proxy-auth-github-list | proxy-auth-github-remove | proxy-auth-add | proxy-auth-list | proxy-auth-remove)
    [[ -f $state/ssh-port && -n $VM_SSH_PUBLIC_KEY ]] || {
        echo 'SSH requires a VM created with VM_SSH_PUBLIC_KEY configured in vm/config.env.' >&2
        exit 1
    }
    port=$(<"$state/ssh-port")
    [[ $port == "$VM_SSH_PORT" ]] && grep -Fq "sandbox-ssh,tcp,127.0.0.1,$port,,22" <<<"$info" || {
        echo 'Configured SSH port does not match the VM loopback rule.' >&2
        exit 1
    }
    admin_ssh=(-F /dev/null -o ConnectTimeout=10 -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$state/known_hosts"
        -o ForwardAgent=no -o IdentitiesOnly=yes -o ClearAllForwardings=yes -o HostKeyAlgorithms=ssh-ed25519
        -o PreferredAuthentications=publickey -i "${VM_SSH_PUBLIC_KEY%.pub}" -p "$port" vmadmin@127.0.0.1)
    case "$1" in
    workspace-list | workspace-select | workspace-status | vm-diagnose | browser-check | vm-bwrap-enable | vm-bwrap-disable)
        if [[ $1 == workspace-select ]]; then
            [[ ${PROJECT:-} =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || {
                echo 'Use make workspace-select PROJECT=name' >&2
                exit 2
            }
        fi
        exec ssh -T "${admin_ssh[@]}" "sudo -n -H -u sandbox /usr/local/bin/codex-remote $1" <<<"${PROJECT:-}"
        ;;
    proxy-auth-github)
        exec python3 scripts/github_auth.py ssh -T "${admin_ssh[@]}" \
            '{ test -f /etc/codex-sandbox/review-v19 || test -f /etc/codex-sandbox/review-v18 || test -f /etc/codex-sandbox/review-v17; } && exec sudo -n /usr/local/bin/sandbox proxy-auth-github || { echo "Check enrollment and run make remote to upgrade." >&2; exit 1; }'
        ;;
    vm-rotate-password)
        exec python3 scripts/vm_auth.py "$state" rotate ssh -T "${admin_ssh[@]}"
        ;;
    approvals | approvals-export | approvals-import | approvals-diff | policies | proxy-requests | proxy-approve | proxy-reject | proxy-allowed | proxy-revoke | proxy-audit)
        if [[ $1 == approvals-* ]]; then
            version=$(ssh -T "${admin_ssh[@]}" 'if test -f /etc/codex-sandbox/review-v19 || test -f /etc/codex-sandbox/review-v18; then echo current; elif test -f /etc/codex-sandbox/review-v17; then echo legacy; fi' </dev/null)
            if [[ $version == legacy && $1 != approvals-import && -f $state/recovery-password ]]; then
                exec python3 scripts/review.py "$1" legacy "$state" ssh -T "${admin_ssh[@]}"
            fi
            [[ $version == current ]] || {
                echo 'This broker needs an upgrade. Finish active work and run make remote.' >&2
                exit 1
            }
        fi
        operation=network-review
        if [[ $1 == approvals* || $1 == policies ]]; then operation=docker-review; fi
        exec python3 scripts/review.py "$1" ssh -T "${admin_ssh[@]}" "sudo -n /usr/local/bin/sandbox $operation"
        ;;
    approval-show | approve | reject | revoke | audit | proxy-auth-github | proxy-auth-github-list | proxy-auth-github-remove | proxy-auth-add | proxy-auth-list | proxy-auth-remove)
        arg=''
        case "$1" in
        approval-show | approve | reject) arg=${REQUEST:-} ;;
        revoke) arg=${POLICY:-} ;;
        esac
        if [[ $1 != approvals && $1 != policies && $1 != audit && $1 != proxy-auth-* ]]; then
            [[ $arg =~ ^[0-9a-f]{12,64}$ ]] || {
                echo 'Supply REQUEST=id or POLICY=id for revoke' >&2
                exit 1
            }
        fi
        exec ssh -tt -F /dev/null -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$state/known_hosts" \
            -o ForwardAgent=no -o IdentitiesOnly=yes -o ClearAllForwardings=yes -o HostKeyAlgorithms=ssh-ed25519 \
            -i "${VM_SSH_PUBLIC_KEY%.pub}" -p "$port" vmadmin@127.0.0.1 "sudo -n /usr/local/bin/sandbox $1 $arg"
        ;;
    esac
    if [[ $1 != ssh ]]; then
        source "$root/vm/virtualbox/remote.sh"
        exit 0
    fi
    grep -Fxq 'VMState="running"' <<<"$info" || {
        echo 'Start the VM first.' >&2
        exit 1
    }
    exec ssh -F /dev/null -o IdentitiesOnly=yes -o PreferredAuthentications=publickey \
        -o ForwardAgent=no -o ClearAllForwardings=yes -o StrictHostKeyChecking=ask \
        -o UserKnownHostsFile="$state/known_hosts" -o HostKeyAlgorithms=ssh-ed25519 \
        -i "${VM_SSH_PUBLIC_KEY%.pub}" -p "$port" vmadmin@127.0.0.1
    ;;
paste)
    grep -Fxq 'VMState="running"' <<<"$info" || {
        echo 'Start the VM first.' >&2
        exit 1
    }
    layout=us
    if [[ -f $state/keyboard-layout ]]; then layout=$(<"$state/keyboard-layout"); fi
    python3 vm/virtualbox/paste.py "$id" "${VM_PASTE_LAYOUT:-$layout}"
    ;;
start) vbox startvm "$id" --type headless ;;
stop) vbox controlvm "$id" acpipowerbutton ;;
status) grep -E '^(name|VMState|memory|cpus)=' <<<"$info" ;;
console) vbox startvm "$id" --type separate ;;
destroy)
    grep -Fxq 'VMState="poweroff"' <<<"$info" || {
        echo 'Power off first'
        exit 1
    }
    read -r -p "Permanently delete $VM_NAME and all its data? Type DELETE $id: " answer
    [[ $answer == "DELETE $id" ]]
    if [[ -s $state/browser/machine-id ]]; then
        worker=$(cat "$state/browser/machine-id")
        worker_info=$(vbox showvminfo "$worker" --machinereadable)
        grep -Fxq "name=\"pw-$id\"" <<<"$worker_info"
        grep -Fxq 'VMState="poweroff"' <<<"$worker_info" || {
            echo "Power off the browser worker first."
            exit 1
        }
        vbox unregistervm "$worker" --delete
    fi
    vbox unregistervm "$id" --delete
    rm -rf -- "$state"
    ;;
*) exit 2 ;;
esac

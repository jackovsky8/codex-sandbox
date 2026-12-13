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
    mkdir -p "$state"
    cd "$state"
    python3 "$root/vm/seed.py" .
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
    vbox modifymedium disk "$state/disk.vdi" --resize "$((VM_DISK_GB * 1024))"
    id=$(cat /proc/sys/kernel/random/uuid)
    vbox createvm --name "$VM_NAME" --uuid "$id" --basefolder "$state/machines" --ostype Ubuntu_64 --register
    echo "$id" >machine-id
    vbox modifyvm "$id" --cpus "$VM_CPUS" --memory "$VM_MEMORY_MB" \
        --nic1 nat --nat-localhostreachable1 off --nat-dns-proxy1 on \
        --ioapic on --rtc-use-utc on --boot1 disk --boot2 none --boot3 none --boot4 none \
        --usb-ohci off --usb-ehci off --usb-xhci off --clipboard-mode disabled \
        --drag-and-drop disabled --graphicscontroller vmsvga --vram 32
    vbox storagectl "$id" --name SATA --add sata --controller IntelAhci
    vbox storageattach "$id" --storagectl SATA --port 0 --type hdd --medium "$state/disk.vdi"
    vbox storageattach "$id" --storagectl SATA --port 1 --type dvddrive --medium "$state/seed.iso"
    vbox startvm "$id" --type separate
    exit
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
    vbox unregistervm "$id" --delete
    rm -rf -- "$state"
    ;;
*) exit 2 ;;
esac

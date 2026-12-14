#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
root=$PWD
state=$(realpath -e "$1")
[[ $state == "$root"/.vm/* && -f $state/machine-id ]]
dir="$state/browser"
name="pw-$(cat "$state/machine-id")"
port=${VM_BROWSER_SSH_PORT:-2298}
[[ $port =~ ^[1-9][0-9]{3,4}$ && $port -ge 1024 && $port -le 65535 ]]
mkdir -p "$dir"
cd "$dir"
exec 8>lock
flock -w 10 8
if [[ ! -s machine-id ]]; then
    cache="$root/.docker-local/pw-cloud"
    mkdir -p "$cache"
    (
        cd "$cache"
        image=ubuntu-24.04-server-cloudimg-amd64.img
        if [[ ! -s $image ]]; then
            for f in SHA256SUMS SHA256SUMS.gpg "$image"; do
                curl -fsSL --proto '=https' --retry 3 -o "$f" "https://cloud-images.ubuntu.com/releases/noble/release/$f"
            done
        fi
        gpgv --keyring /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg SHA256SUMS.gpg SHA256SUMS
        grep -E ' [* ]ubuntu-24.04-server-cloudimg-amd64.img$' SHA256SUMS | sha256sum -c -
        qemu-img convert -f qcow2 -O vdi "$image" "$dir/disk.vdi"
    )
    ssh-keygen -q -t ed25519 -N '' -f key
    cat >user-data <<SEED
#cloud-config
users:
  - name: relay
    lock_passwd: true
    shell: /bin/bash
    ssh_authorized_keys:
      - 'restrict,command="/usr/bin/socat STDIO UNIX-CONNECT:/run/browser.sock" $(cat key.pub)'
disable_root: true
ssh_pwauth: false
write_files:
  - path: /opt/playwright.sh
    encoding: b64
    content: $(base64 -w0 "$root/sandbox/playwright.sh")
  - path: /opt/tunnel.cjs
    encoding: b64
    content: $(base64 -w0 "$root/sandbox/tunnel.cjs")
  - path: /opt/worker.cjs
    encoding: b64
    content: $(base64 -w0 "$root/vm/worker.cjs")
  - path: /opt/install.sh
    encoding: b64
    content: $(base64 -w0 "$root/vm/worker-init.sh")
runcmd:
  - [bash, -ec, "cat /etc/ssh/ssh_host_ed25519_key.pub >/dev/ttyS1; bash /opt/install.sh >/dev/ttyS1 2>&1"]
SEED
    echo "instance-id: $name" >meta-data
    genisoimage -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data
    VBoxManage modifymedium disk "$dir/disk.vdi" --resize 12288
    id=$(cat /proc/sys/kernel/random/uuid)
    VBoxManage createvm --name "$name" --uuid "$id" --basefolder "$dir/machines" --ostype Ubuntu_64 --register
    echo "$id" >machine-id
    VBoxManage modifyvm "$id" --cpus 2 --memory 3072 --nic1 nat --nat-localhostreachable1 off --nat-dns-proxy1 on --natpf1 "worker,tcp,127.0.0.1,$port,,22" --ioapic on --rtc-use-utc on --boot1 disk --boot2 none --boot3 none --boot4 none --clipboard-mode disabled --drag-and-drop disabled --uart2 0x2F8 3 --uartmode2 file "$dir/serial"
    VBoxManage storagectl "$id" --name SATA --add sata --controller IntelAhci
    VBoxManage storageattach "$id" --storagectl SATA --port 0 --type hdd --medium "$dir/disk.vdi"
    VBoxManage storageattach "$id" --storagectl SATA --port 1 --type dvddrive --medium "$dir/seed.iso"
fi
id=$(cat machine-id)
info=$(VBoxManage showvminfo "$id" --machinereadable)
grep -Fxq "name=\"$name\"" <<<"$info"
if grep -Eq '^VMState="(poweroff|aborted|saved)"$' <<<"$info"; then
    VBoxManage startvm "$id" --type headless
fi
if [[ ! -s known_hosts ]]; then
    until grep -q '^READY' serial 2>/dev/null; do
        ((SECONDS < 1200)) || exit 1
        sleep 3
    done
    read -r kind key _ <serial
    [[ $kind == ssh-ed25519 && $key =~ ^[a-zA-Z0-9+/]+=*$ ]]
    printf '[127.0.0.1]:%s %s %s\n' "$port" "$kind" "$key" >known_hosts
fi

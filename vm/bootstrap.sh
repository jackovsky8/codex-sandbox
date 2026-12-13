#!/usr/bin/env bash
# Run only from a reviewed, administrator-controlled copy of the installer.
set -euo pipefail
cd "$(dirname "$0")/.."
source /etc/os-release
fail() {
    echo "$*" >&2
    exit 1
}
[[ $EUID == 0 && $ID == ubuntu && $VERSION_ID == 26.04 && $(uname -m) == x86_64 ]] || fail 'Requires root on Ubuntu Server 26.04 amd64'
systemd-detect-virt --vm --quiet || fail 'Refusing to provision outside a VM'
[[ $(nproc) -ge 2 && $(awk '/MemTotal/{print $2}' /proc/meminfo) -ge 7500000 ]] || fail 'Allocate at least 2 CPUs and 8 GiB RAM'
[[ $(df -Pm /opt | awk 'END {print $4}') -ge 16384 ]] || fail 'Need 16 GiB free under /opt'
dest=/opt/codex-sandbox
marker=/etc/codex-sandbox
if [[ ! -f $marker/managed ]]; then
    ! id sandbox &>/dev/null || fail 'Existing sandbox account'
    [[ ! -e $dest && ! -e /var/lib/docker && ! -S /run/docker.sock ]] || fail 'Requires a fresh guest without Docker or an existing deployment'
    install -d -m 755 "$marker"
    touch "$marker/managed"
fi
[[ $PWD != "$dest" ]] || fail 'Use the original trusted installer directory'
export DEBIAN_FRONTEND=noninteractive
source vm/modules/prerequisites.sh
source vm/modules/users.sh
source vm/modules/hardening.sh
source vm/modules/firewall.sh
source vm/modules/docker.sh
install -d -m 755 -o sandbox -g sandbox "$dest"
python3 vm/seed.py --archive | as_user tar xzf - -C "$dest" --no-same-owner
source vm/modules/systemd.sh
as_user make -C "$dest" setup
if [[ ! -e $dest/config/approved.json && ! -e $dest/config/candidates.json ]]; then
    as_user make -C "$dest" resolve-images
fi
echo 'Provisioned. Review image digests as sandbox in /opt/codex-sandbox before startup.'

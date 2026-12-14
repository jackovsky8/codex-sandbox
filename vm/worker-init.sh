#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
sed -i 's|http://|https://|g' /etc/apt/sources.list.d/ubuntu.sources
apt-get update
apt-get install -y --no-install-recommends curl ca-certificates xz-utils socat
cd /tmp
node=node-v22.22.3-linux-x64
curl -fsSLO "https://nodejs.org/dist/v22.22.3/$node.tar.xz"
curl -fsSL https://nodejs.org/dist/v22.22.3/SHASUMS256.txt | grep "  $node.tar.xz$" | sha256sum -c -
tar xf "$node.tar.xz" -C /usr/local --strip-components=1
bash /opt/playwright.sh
useradd -M -s /usr/sbin/nologin codex
cat >/etc/systemd/system/browser.socket <<'UNIT'
[Socket]
ListenStream=/run/browser.sock
SocketUser=relay
SocketMode=0600
Accept=yes
MaxConnections=1
[Install]
WantedBy=sockets.target
UNIT
cat >/etc/systemd/system/browser@.service <<'UNIT'
[Service]
User=codex
StandardInput=socket
StandardOutput=socket
StandardError=journal
ExecStart=/usr/local/bin/node /opt/worker.cjs
Environment=HOME=/tmp PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
NoNewPrivileges=yes
PrivateNetwork=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
CapabilityBoundingSet=
RestrictRealtime=yes
MemoryMax=1800M
TasksMax=512
RuntimeMaxSec=3600
UNIT
cat >/etc/apparmor.d/playwright-shell <<'PROFILE'
abi <abi/4.0>,
include <tunables/global>
profile playwright-shell /opt/ms-playwright/chromium_headless_shell-1248/**/chrome-headless-shell {
  include <abstractions/base>
  userns,
  # Kernel capability set is empty outside the Chromium-created namespace.
  capability sys_admin,
  capability sys_chroot,
  capability setuid,
  capability setgid,
  network,
  signal (send,receive) peer=playwright-shell,
  signal (receive) peer=unconfined,
  ptrace (read,trace,readby,tracedby) peer=playwright-shell,
  /opt/ms-playwright/** mrix,
  /etc/** r,
  /sys/** r,
  /proc/ r,
  /sys/ r,
  /dev/ r,
  /etc/ r,
  / r,
  /proc/** r,
  owner /proc/[0-9]*/{setgroups,uid_map,gid_map} w,
  owner /proc/[0-9]*/task/[0-9]*/comm w,
  owner /proc/[0-9]*/oom_score_adj w,
  /usr/share/** r,
  /var/cache/fontconfig/** r,
  owner /tmp/** rwkm,
  owner /dev/shm/** rwkm,
  /tmp/ rw,
  /dev/shm/ rw,
  /dev/urandom r,
  /dev/null rw,
}
PROFILE
apparmor_parser -r /etc/apparmor.d/playwright-shell
systemctl daemon-reload
systemctl enable --now browser.socket
systemctl is-active browser.socket
find /opt/ms-playwright -name "*shell" -type f
echo READY >/dev/ttyS1

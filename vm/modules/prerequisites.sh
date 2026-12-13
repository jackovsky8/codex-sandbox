apt-get update
apt-get install -y --no-install-recommends ca-certificates curl gnupg git make python3 python3-yaml nftables uidmap slirp4netns dbus-user-session unattended-upgrades console-setup
cat >/etc/apt/apt.conf.d/52codex-security <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
Unattended-Upgrade::Automatic-Reboot "false";
CONF
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer
timedatectl set-ntp true

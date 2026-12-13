# The administrator uses the console unless key-only SSH was requested.
if [[ -s $marker/ssh-source ]]; then
    command -v sshd >/dev/null || fail 'Install and configure OpenSSH keys before opting in'
    install -d /etc/ssh/sshd_config.d
    cat >/etc/ssh/sshd_config.d/00-codex-sandbox.conf <<'CONF'
PermitRootLogin no
DenyUsers sandbox
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
AllowAgentForwarding no
AllowTcpForwarding no
CONF
    sshd -t
    systemctl try-reload-or-restart ssh.service
fi

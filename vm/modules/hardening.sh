# The administrator uses the console unless key-only SSH was requested.
if [[ -s $marker/ssh-source ]]; then
    if ! command -v sshd >/dev/null; then
        apt-get install -y --no-install-recommends openssh-server
    fi
    install -d -m 755 /run/sshd
    ssh-keygen -A
    install -d /etc/ssh/sshd_config.d
    cat >/etc/ssh/sshd_config.d/00-codex-sandbox.conf <<'CONF'
PubkeyAuthentication yes
PermitRootLogin no
DenyUsers sandbox
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
DisableForwarding yes
AllowAgentForwarding no
AllowTcpForwarding no
CONF
    sshd -t
    systemctl enable --now ssh.service
    systemctl reload ssh.service
fi

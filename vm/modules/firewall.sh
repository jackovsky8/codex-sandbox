# Only the resolver may query upstream DNS. Applications use the local stub.
systemctl is-active --quiet systemd-resolved || fail 'systemd-resolved required'
grep -Eq '^nameserver 127\.0\.0\.53' /etc/resolv.conf || fail 'Configure the systemd-resolved stub first'
ssh_rule=''
if [[ -s $marker/ssh-source ]]; then
    cidr=$(python3 -c 'import ipaddress,sys; print(ipaddress.IPv4Network(sys.stdin.read().strip()))' <"$marker/ssh-source")
    ssh_rule="ip saddr $cidr tcp dport 22 accept"
elif [[ -n ${SSH_CONNECTION:-} || -n ${SSH_CLIENT:-} ]] || ss -Htn state established '( sport = :22 )' | grep -q .; then
    fail 'Configure /etc/codex-sandbox/ssh-source from the console before using SSH'
fi
cat >"$marker/firewall.nft" <<RULES
table inet codex_vm
flush table inet codex_vm
table inet codex_vm {
    chain input {
        type filter hook input priority filter; policy drop;
        iifname "lo" accept
        ct state established,related accept
        meta nfproto ipv4 udp sport 67 udp dport 68 accept
        $ssh_rule
    }
    chain forward {
        type filter hook forward priority filter; policy drop;
    }
    chain output {
        type filter hook output priority filter; policy drop;
        oifname "lo" accept
        ct state established,related accept
        meta nfproto ipv6 drop
        udp sport 68 udp dport 67 accept
        meta skuid $(id -u systemd-resolve) udp dport 53 accept
        meta skuid $(id -u systemd-resolve) tcp dport 53 accept
        ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16, 198.18.0.0/15, 224.0.0.0/3 } drop
        udp dport 123 accept
        tcp dport { 80, 443, 4460 } accept
    }
}
RULES
nft -c -f "$marker/firewall.nft"
cat >/etc/systemd/system/codex-firewall.service <<'UNIT'
[Unit]
Description=Codex VM network policy
DefaultDependencies=no
After=local-fs.target nftables.service
Before=network-pre.target
Wants=network-pre.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/codex-sandbox/firewall.nft
[Install]
WantedBy=multi-user.target
UNIT
dropin="/etc/systemd/system/user@$uid.service.d"
install -d "$dropin"
cat >"$dropin/sandbox.conf" <<'UNIT'
[Unit]
Requires=codex-firewall.service
After=codex-firewall.service
[Service]
Delegate=cpu memory pids
UNIT
systemctl daemon-reload
systemctl enable codex-firewall.service
if systemctl is-active --quiet codex-firewall.service; then
    nft -f "$marker/firewall.nft"
else
    systemctl start codex-firewall.service
fi

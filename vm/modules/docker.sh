# Prevent the system daemon from starting even during package installation.
systemctl mask --now docker.socket docker.service
install -d -m 755 /etc/apt/keyrings
key=$(mktemp)
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o "$key"
gpg --show-keys --with-colons "$key" | awk -F: '$1=="fpr" && !seen++ {ok=($10=="9DC858229FC7DD38854AE2D88D81803C0EBFCD88")} END {exit !ok}'
install -m 644 "$key" /etc/apt/keyrings/docker.asc
rm "$key"
echo 'deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu resolute stable' >/etc/apt/sources.list.d/codex-docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-ce-rootless-extras docker-buildx-plugin docker-compose-plugin
loginctl enable-linger sandbox
systemctl start "user@$uid.service"
as_user mkdir -p /home/sandbox/.config/docker
as_user bash -c 'cd "$HOME"; if [[ ! -e .config/docker/daemon.json ]]; then
    echo "$1" > .config/docker/daemon.json
fi
dockerd-rootless-setuptool.sh install' bash '{"log-driver":"local","log-opts":{"max-size":"10m","max-file":"3"}}'
as_user systemctl --user enable --now docker.service

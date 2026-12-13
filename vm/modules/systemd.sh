install -D -m 644 vm/systemd/codex-sandbox.service /etc/systemd/user/codex-sandbox.service
as_user systemctl --user daemon-reload
as_user systemctl --user enable codex-sandbox.service

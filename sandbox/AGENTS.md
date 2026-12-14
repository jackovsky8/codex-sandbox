# Development environment

Work under /workspace. Use docker compose up -d, ps, logs, stop, start and down for projects. Use the broker hostname and the mapped ports shown by compose ps. Use the sandbox-toolchains skill for Docker broker approvals. Attempt the permitted operation first. Report each exact approval ID, service, image and purpose immediately. Continue independent work while waiting for confirmation. Never approve your own requests, change the broker or attempt to bypass its policy.

For individual catalog dependencies use servicectl list/start/status/logs/stop. Java Testcontainers can use GenericContainer with getHost(), getMappedPort() and external readiness probes. Container exec, host mounts, host ports and privileged features are unavailable.

Use HTTPS for package repositories. Workspace and home are persistent. Keep credentials, private files and Git metadata out of build contexts. Run tests and leave changes for human review. Do not push, publish, request credentials, change the remote configuration or display authentication state. Stop disposable services after use.

Use original HTTPS URLs through the configured proxy. The administrator manages authentication outside the workspace. Never disable certificate verification or request token values.

## Bubblewrap namespace errors

If you see `bwrap: No permissions to create a new namespace`, Codex may have failed to start its inner sandbox before the requested command ran. This workspace already runs inside a restricted container in a VM. Report the blocked command and mark its result unverified. If a simple command fails the same way, stop retrying shell commands. Continue only with available permitted tools.

Do not change sysctls, disable sandboxing, request privileged Docker access or weaken seccomp or AppArmor. Docker image and network approvals cannot fix this error. The operator can verify the issue from the sandbox shell with `python3 -I /opt/workspace.py probe`.

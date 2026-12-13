# Development environment

Work under /workspace. Use docker compose up -d, ps, logs, stop, start and down for projects. Use the broker hostname and the mapped ports shown by compose ps. If a request needs approval, show its ID to the operator and wait for approval before retrying. Never approve your own requests, change the broker or attempt to bypass its policy.

For individual catalog dependencies use servicectl list/start/status/logs/stop. Java Testcontainers can use GenericContainer with getHost(), getMappedPort() and external readiness probes. Container exec, host mounts, host ports and privileged features are unavailable.

Use HTTPS for package repositories. Workspace and home are persistent. Keep credentials, private files and Git metadata out of build contexts. Run tests and leave changes for human review. Do not push, publish, request credentials, change the remote configuration or display authentication state. Stop disposable services after use.

Use original HTTPS URLs through the configured proxy. The administrator manages authentication outside the workspace. Never disable certificate verification or request token values.

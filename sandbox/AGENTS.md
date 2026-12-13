# Development environment

Use servicectl list/start/status/logs/stop for approved dependencies. The Docker API is unavailable. Use the returned hostname and port; do not assume localhost. Never request host mounts or privileged containers. Use HTTPS for package repositories. Workspace and home are persistent and contain no host-mounted files.

Clone public repositories over HTTPS under /workspace. Run tests and leave changes for human review. Do not push, publish, request credentials, change the remote configuration or display authentication state. Stop disposable services after use.

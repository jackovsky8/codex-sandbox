# Codex Sandbox

Single-user, single-workspace development harness with optional ChatGPT Remote. Designed for a **dedicated non-sudo Linux account inside a dedicated VM**, with its own rootless Docker daemon. Do not run this alongside sensitive workloads on your regular Docker daemon. This is a runnable implementation candidate, not an independently audited security product.

## Dedicated VM deployment

See the [Ubuntu Server 26.04 LTS installer](vm/README.md) for VirtualBox automation and installation on a fresh Proxmox or cloud guest. Run `make vm-create` on a Linux VirtualBox host or `sudo make vm-bootstrap` from a trusted checkout inside a fresh guest.

## Prerequisites

Linux, Docker Engine 28+ rootless, Compose v2, cgroup v2 with systemd, Python 3, GNU Make, outbound internet for initial image pulls/builds. Rootless installation: https://docs.docker.com/engine/security/rootless/. Run every command below as the dedicated account, never sudo. Set a VM disk size/quota and firewall that denies access to host/LAN services (including public IPs that route back to your LAN). Do not mount host directories or secrets. The setup checks rootless mode, not whether the account or VM is actually dedicated.

## Install

If a missing desktop credential helper blocks anonymous pulls, run `mkdir -m 700 .docker-local` once. Make uses this ignored directory as a separate Docker client configuration while it exists. Your normal login and context remain unchanged.

```sh
make check
make setup
make resolve-images
# Review config/candidates.json and upstream image provenance/scans.
make approve-images
make start
make security-test
make login
make remote-start
make remote-status
make remote-pair
```

`make resolve-images` pulls the tagged candidates on the host. `make approve-images` requires explicit confirmation and stores the exact registry digests; only these locally available images may be started by the broker. Tags and the selected Codex version are editable by the administrator. The initial base image tags and build dependencies are not fully digest-pinned; review and pin them for a production deployment. Rebuilds can therefore vary. The default Codex version is 0.177.4, matching the previously reported installation, not a claim that it is the latest. If a candidate image or CLI version is unavailable, adjust the catalog or `.env`, then repeat approval/build. Do not approve unknown images blindly.

## Connect from ChatGPT

Use a private terminal for login and pairing. Open Remote in the ChatGPT mobile app with the same account and follow the pairing prompts. Select the sandbox and work under `/workspace`. Try asking Codex to clone a public project over HTTPS, start PostgreSQL with `servicectl`, run integration tests and leave a diff for review. No repository write credentials are provided.

Remote mode replaces the idle Codex container with the experimental foreground `codex remote-control --no-daemon` process. The connection goes through the HTTPS proxy. No host ports are published. Enable the rootless Docker user service at boot and user lingering on the VM for unattended reboot recovery. The remote container, proxy and broker use Docker's unless-stopped restart policy. Named volumes preserve login and work. Restarting a container can interrupt active jobs.

- Run `make doctor` after startup. For older installations remove DOCKER_SOCKET from .env and update CODEX_VERSION before rebuilding. Existing home volumes retain their previous configuration.
- `make remote-status` checks local login and process presence. Confirm connectivity from the app. If pairing fails, check `make remote-help`, account eligibility and proxy policy. Remote container logging is disabled to keep pairing information out of Docker logs.
- `make remote-stop` recreates the idle container and interrupts running work. Use `make codex` for local sessions. `make logout` also signs out locally. Remove the paired machine from your account when retiring it.
- `make stop` disables remote startup and brings down the stack. Use Make for lifecycle operations so the local remote-mode marker and derived socket path are respected.

See [SECURITY.md](SECURITY.md) before granting access.

## Usage

```sh
make shell
servicectl list
servicectl start postgres
servicectl status postgres
servicectl logs postgres
# wait for PostgreSQL readiness before running integration tests
export QUARKUS_DATASOURCE_JDBC_URL=jdbc:postgresql://postgres:5432/test
export QUARKUS_DATASOURCE_USERNAME=test
export QUARKUS_DATASOURCE_PASSWORD=test
export QUARKUS_DEVSERVICES_ENABLED=false
mvn clean verify
servicectl stop postgres
```

Services: PostgreSQL at postgres:5432 (test/test, database test), Redis at redis:6379, Keycloak at keycloak:8080 (admin/test), WireMock at wiremock:8080. Disposable test credentials only. Service data is disposable and containers expire after four hours. The broker retries cleanup every 30 seconds while running. `make stop` removes broker-managed services before bringing down Compose; workspace/home named volumes persist. Back up or export workspace data deliberately. `docker compose cp` is an administrator operation, not accessible to the agent. `make status`, `make logs`, `make shell`, `make unit-test` are also available. To update the approved catalog, stop the stack, edit catalog.json, resolve and approve again, then start. To update Codex, stop, change CODEX_VERSION in .env, rebuild and start. Review changes first.

## Security model and limitations

- Codex is non-root, has no Docker socket, no host mounts, no capabilities, no privilege escalation, read-only root filesystem, bounded CPU/RAM/PIDs. Workspace and home are writable named volumes. Agent code may read/modify its own authentication state, so use a separate account/short-lived credentials where possible. No confidential files should be placed in the sandbox.
- The broker alone receives the Docker socket. This makes the broker trusted: compromise of it can control the dedicated daemon. It accepts only exact service names and bodyless requests, owns its containers by labels, sets resources and rejects arbitrary Docker parameters. No exposed host ports. PostgreSQL/Redis use read-only roots; Keycloak/WireMock use writable container layers for initialization compatibility. The API has no multi-user authentication; network access to the private control network defines the single trusted session. Never connect another user to it. Do not use for multi-tenant work.
- Isolated Docker bridge gateway mode removes the host bridge address; the agent has no ordinary internet-facing network. Only the proxy has an uplink. The proxy permits HTTPS CONNECT to configured domains on TCP 443, resolves IPv4 and rejects non-global addresses, connects to the checked address, and does not permit raw HTTP. It does not inspect TLS, prevent exfiltration to permitted destinations, or provide a comprehensive DNS/traffic security guarantee. DNS, proxy bypass behavior, and network isolation require testing on the target engine. Add an independent VM firewall and outbound DNS controls for a stronger boundary. Git over SSH is not enabled; use HTTPS. Maven proxy settings and HTTPS package registries are included. Some registries/auth endpoints may need explicit allowlist changes; edit config/domains.txt and restart proxy, never attach the agent to uplink.
- Resource controls do not impose a storage quota. Set a VM disk quota; persistent volumes and image-created anonymous volumes can grow. Containers can communicate within their shared service network. Rootless Docker shares the host kernel, so use a dedicated VM for hostile code.
- Native Codex workspace-write sandbox is configured. Nested sandboxing may fail under Docker seccomp or kernel user-namespace restrictions. Do not make the container privileged, expose the host socket or disable seccomp to fix it.
- Testcontainers cannot use this broker as a Docker API. Use external test dependencies or adapt Quarkus Dev Services. This is deliberate.

## Validation

`make unit-test` exercises allowlisted domain matching and IP filtering. `make security-test` is an on-host integration smoke test for non-root execution, immutable root filesystem, missing Docker socket, rejected raw broker parameters and unknown services, direct internet denial, proxy allow/deny, container restrictions, DNS aliases and TCP readiness for each service. It does not prove security against all escape methods. Run it before login. Run `make check` for broker and proxy tests, secret checks, shell syntax and both Compose configurations. CI also builds images.

For remote acceptance, start a harmless timed task writing a file under /workspace, disconnect the phone for over five minutes, then reconnect and verify the result. Restart the proxy and verify a new task works. Reboot the VM and repeat. Finally run `make logout` and confirm remote execution stops. These checks require a live account and a dedicated VM.

## Formatting and validation

Run `make help` for the grouped command list. The default target remains `setup`.

| Command             | Purpose                                                                  |
| ------------------- | ------------------------------------------------------------------------ |
| `make format`       | Apply formatting to eligible source files                                |
| `make format-check` | Report files that need formatting without writing them                   |
| `make format-build` | Build the pinned Linux amd64 formatter image                             |
| `make lint`         | Run Ruff diagnostics and Bash syntax checks without fixes                |
| `make check`        | Run formatting, lint, unit tests, secret scanning and Compose validation |

The first run builds a local image using Docker. Later runs reuse it until a tool input changes. The formatter runs offline with a read-only root filesystem. Only selected file contents cross standard input and output. Python 3, Git, Make and Docker are sufficient for formatting a checkout. CI selects the runner daemon with `FORMAT_DOCKER_HOST`. Sandbox lifecycle commands always use rootless Docker.

The selection includes tracked and non-ignored untracked sources. Private deployment paths, local environment overrides, generated approvals, symlinks and binary files are excluded. Review new sources before formatting. Unknown text formats are reported. Provisioned guests use the bundled source list. Run formatting before committing so CI sees the same contents.

Ruff formats Python including `sandbox/servicectl`. shfmt handles Bash, dockerfmt handles Dockerfiles, Taplo handles TOML and Prettier handles YAML, Markdown, JSON and XML. Plain text and systemd files get whitespace cleanup. Makefile normalization preserves recipe tabs and significant trailing spaces. A changed snapshot must produce identical output on the next pass before any source files are updated.

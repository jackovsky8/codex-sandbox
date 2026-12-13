# Codex Sandbox

Single-user, single-workspace local development harness. Designed for a **dedicated non-sudo Linux account inside a dedicated VM**, with its own rootless Docker daemon. Do not run this alongside sensitive workloads on your regular Docker daemon. This is a runnable implementation candidate, not an independently audited security product.

## Prerequisites

Linux, Docker Engine 28+ rootless, Compose v2, cgroup v2 with systemd, Python 3, GNU Make, outbound internet for initial image pulls/builds. Rootless installation: https://docs.docker.com/engine/security/rootless/. Run every command below as the dedicated account, never sudo. Set a VM disk size/quota and firewall that denies access to host/LAN services (including public IPs that route back to your LAN). Do not mount host directories or secrets. The setup checks rootless mode, not whether the account or VM is actually dedicated.

## Install

```sh
make setup
make resolve-images
# Review config/candidates.json and upstream image provenance/scans.
make approve-images
make start
make security-test
make login
make codex
```

`make resolve-images` pulls the tagged candidates on the host. `make approve-images` requires explicit confirmation and stores the exact registry digests; only these locally available images may be started by the broker. Tags and the selected Codex version are editable by the administrator. The initial base image tags and build dependencies are not fully digest-pinned; review and pin them for a production deployment. Rebuilds can therefore vary. The default Codex version is 0.174.0, matching the previously reported installation, not a claim that it is the latest. If a candidate image or CLI version is unavailable, adjust the catalog or `.env`, then repeat approval/build. Do not approve unknown images blindly.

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
- Native Codex workspace-write sandbox is configured. Nested sandboxing may fail under Docker seccomp or kernel user-namespace restrictions. Do not make the container privileged, expose the host socket or disable seccomp to fix it. If necessary, and only after reviewing the outer boundary and running security tests, an administrator can explicitly run `docker compose exec codex codex --sandbox danger-full-access --ask-for-approval never`. That disables the inner sandbox and relies entirely on the outer container/VM; it is not the default.
- This project supports interactive local CLI login. Remote ChatGPT/Codex app-server registration is not automated or verified; `make remote-help` shows the installed CLI's available options. Do not reuse your host's existing remote daemon or expose a raw app-server port. The Agents API self-hosted executor is a different integration and is not included.
- Testcontainers cannot use this broker as a Docker API. Use external test dependencies or adapt Quarkus Dev Services. This is deliberate.

## Validation

`make unit-test` exercises allowlisted domain matching and IP filtering. `make security-test` is an on-host integration smoke test for non-root execution, immutable root filesystem, missing Docker socket, rejected raw broker parameters and unknown services, direct internet denial, proxy allow/deny, container restrictions, DNS aliases and TCP readiness for each service. It does not prove security against all escape methods. Run it before login. Docker is unavailable in the generation environment, so image builds, runtime tests, login and remote registration were not executed there. Python syntax, shell syntax and proxy policy unit tests were checked. Review the broker and proxy before trusting them.

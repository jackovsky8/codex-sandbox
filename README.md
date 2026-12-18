# Codex Sandbox

Single-user, single-workspace development harness with optional ChatGPT Remote. Designed for a **dedicated non-sudo Linux account inside a dedicated VM**, with its own rootless Docker daemon. Do not run this alongside sensitive workloads on your regular Docker daemon. This is a runnable implementation candidate, not an independently audited security product.

## Start ChatGPT Remote

From a private terminal on your Linux host, install the [VirtualBox prerequisites](vm/README.md#virtualbox-on-linux) and run this command in the repository.

```sh
make remote
```

The launcher creates a headless Ubuntu VM or starts your existing one. It waits for provisioning and checks the sandbox. First boot can take several minutes. Leave the terminal open until pairing finishes.

1. **Existing SSH-enabled VM only.** On the first connection, compare the SSH fingerprint with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` in the VirtualBox console. Manual guests without a recovery file prompt for the vmadmin password during upgrades. Your workspace stays in place.
2. **Sign in when prompted.** Follow the device login instructions in your terminal. Keep login and pairing codes private.
3. **Open Remote in ChatGPT** with the same account. Pair using the displayed code, select the sandbox and start prompting in `/workspace`. Try “Create a hello.txt file containing Hello and show me its contents.”

You can close the terminal after setup. Leave the host and VM running. Run `make remote` again after a restart. The launcher reuses saved credentials and skips pairing if it previously issued a code. Only the app can confirm connectivity.

| Host command         | Purpose                                                                    |
| -------------------- | -------------------------------------------------------------------------- |
| `make remote-status` | Check the VM, containers, login and local Remote process                   |
| `make remote-pair`   | Request another short-lived code if pairing expired or you changed devices |
| `make remote-stop`   | Disable Remote and return to the idle container, interrupting active tasks |
| `make vm-stop`       | Shut down the VM while retaining the workspace and Remote preference       |
| `make vm-ssh`        | Connect for administration and troubleshooting                             |

Fresh automated VMs use the repository's reviewed default service policy. A custom or changed policy requires explicit approval. The launcher generates a per-VM SSH key and a console recovery password under `.vm/<VM_NAME>/`. Protect this Git-ignored directory. Never share it or commit it.

Remote uses the container hostname `sandbox-<physical-host-short-name>` from the workstation that creates or upgrades the VM. For a managed VM, run `make vm-rotate-password` to replace the recovery password privately. SSH uses its pinned host key and the installed helper permits only specific administration commands without a password. Upgrades can read the owner-only recovery file through SSH standard input.

See [VM administration and recovery](vm/README.md) for SSH, console access, manual setup and older guests. Existing VMs without SSH require manual setup. The launcher never replaces an existing VM.

## Choose the default checkout

Run these commands on the host after `make remote`. Replace `example` with a directory name from the list.

```sh
make workspace-list
make workspace-select PROJECT=example
make workspace-status
```

The launcher automatically chooses the only Git checkout directly under `/workspace`. With multiple checkouts, choose one explicitly. Selection restarts the Codex container and interrupts active tasks. The selection persists in the private home volume under `~/.codex/sandbox-project`. A missing selection target, no repositories or multiple repositories without a selection leave the working directory at `/workspace`. Symlinked directories and paths outside the workspace are rejected. After cloning your first project, run `make remote` again to refresh the running server.

The app-server, managed shell and local Codex CLI start in the selected checkout. Codex keeps `workspace-write` with `/workspace` as an additional writable root. Existing custom root lists are preserved. Check `make workspace-status` for the actual server directory, instruction files, configured roots and native shell health.

The launcher refreshes a marked section of `~/.codex/AGENTS.md` and keeps personal instructions outside it. This section identifies the workspace and checkout even when Git discovery stops at the repository root. Keep shared guidance in `/workspace/AGENTS.md` and project-specific rules and skills in the checkout. The sandbox toolchain skill is also linked under `~/.agents/skills`.

Start a new Remote conversation and select the checkout when the client offers a project choice. Ask Codex to report its initial directory and Git root. A client can supply a separate conversation directory under `~/Documents/Codex`. In that case the global instructions direct project commands to the selected checkout. Existing conversations keep their own directories. A connected Remote session can still have a [blocked native shell](#bubblewrap-cannot-create-a-namespace).

## Run project dependencies on demand

Startup only builds the sandbox infrastructure. Application images are pulled by digest when used. Keycloak, Redis and other test dependencies stay stopped until requested.

### Inside the sandbox

Use a project under `/workspace` with its own Compose file. The repository stores no application-specific configuration. Select a different project name for each parallel run.

```sh
docker compose -p integration up -d
```

A new configuration returns an approval ID before the broker creates any containers. Give the ID to the operator. Unsupported options fail immediately and cannot be approved.

### On the host

Run `make approvals` for Docker requests or `make proxy-requests` for internet access. Both menus use the pinned VM SSH connection. No copying IDs or domains is required.

| Key                 | Action                                                    |
| ------------------- | --------------------------------------------------------- |
| Up / Down           | Select a request                                          |
| Left / Right        | Pending, approved or denied tab                           |
| Enter / Esc         | Expand details or return                                  |
| Page Up / Page Down | Scroll details                                            |
| A / D               | Approve or deny                                           |
| R / U               | Revoke approved access or return a denied item to pending |
| / or F5             | Search or refresh                                         |
| Q                   | Quit                                                      |

Review the exact digests, arguments, permissions and file hashes. Inspect the corresponding files privately. Choose Yes with an arrow and press Enter to confirm. The default is No. Both queues refresh every five seconds and pause while you confirm. Changed selections require a fresh review.

### Trust application rebuilds

Run `make remote` to upgrade an existing VM after finishing active work. Start the intended Compose project inside the sandbox first. Use a stable project name with `docker compose -p disposable-api -f /workspace/STAGE/compose.yml up -d --build` and keep service names stable.

On the host, open `make approvals` for pending requests or `make policies` for approved ones. Use **A** for exact approval or **T** to trust future compiled code. Select literal COPY directories with Space, press Enter, inspect the pinned images and configuration, and confirm. **R** revokes the policy and removes its instances. Details show the approval and last-use times (Unix seconds) and authorization count.

Only single-stage offline packaging builds with the default Dockerfile, no RUN, and simple non-overlapping COPY sources qualify. For example, `COPY quarkus-app/ ./` lets you select `quarkus-app/` for the API service. Within selected directories only files ending in `.jar`, `.class`, `.war`, `.ear`, `.so`, `.dll`, `.wasm` or `.exe` may vary. Extensions identify candidates and cannot establish that their contents are safe. **This grants permission to run new executable code** with the approved runtime access. Keep secrets out of artifacts. Changing the Dockerfile, other files, mounts, runtime settings or image reference needs review. The broker keeps the approved digest even if a registry tag moves. To change it, submit an explicit new digest.

The staging parent can change. An unchanged build reuses its local image. New artifacts rebuild on the next up. Changing to a different policy still requires taking the previous project down.

### Back up Docker approvals

Run `make approvals-export` on the host before VM recreation. Keep the Git-ignored `.vm/policies/docker-policies.json`, its `.sig` companion and `.vm/keys/policy-signing-key` private. They survive normal VM destruction. Export replaces the previous backup. The signed file contains exact and rebuild fingerprints, service names, selected paths, timestamps and image pins. It omits file contents, environment values, pending requests, denials, proxy decisions and credentials.

On managed version 17 VMs with a local recovery file, export and diff use the existing administrator SSH helper to read exact decisions directly from a read-only broker database snapshot. Import and trusted rebuilds require the upgrade.

After `make remote`, run `make approvals-diff` and then `make approvals-import`. Check the signed backup against the active policies and type `IMPORT` once. Import adds missing policies and refuses conflicting decisions. A signature proves origin, not freshness. Refresh the backup after revoking access and avoid restoring obsolete backups. No policy file is loaded automatically.

For scripts use `make approvals PLAIN=1` or `make proxy-requests PLAIN=1`. Redirected output also selects plain mode. The ID commands remain available, including `make approval-show REQUEST=id` and `make approve REQUEST=id`. A changed Compose project supersedes its pending configuration. Approved policies remain valid until revoked.

| Host command             | Purpose                                           |
| ------------------------ | ------------------------------------------------- |
| `make reject REQUEST=id` | Deny a pending request                            |
| `make policies`          | List approved request IDs                         |
| `make revoke POLICY=id`  | Withdraw approval and remove matching instances   |
| `make audit`             | Show the last 200 recorded decisions and requests |

### Retry inside the sandbox

```sh
docker compose -p integration up -d
docker compose -p integration ps
docker compose -p integration logs
docker compose -p integration stop
docker compose -p integration start
docker compose -p integration restart
docker compose -p integration down
```

Connect from Codex to `broker` and the dynamic TCP port reported by `ps`. Ports may change on restart. Services within the project use Compose service names. No port is published on the VM or host. Run `down` before switching an active project to a different approved configuration. Named project volumes persist across `down`. Use disposable data.

### One-off PHP tests

For a prebuilt Compose service, the sandbox accepts this restricted form.

```sh
docker compose run --rm --no-deps --volume "$PWD:/src:ro" --entrypoint php web -n /src/scripts/probe.php example
```

The first attempt queues the exact image, PHP files, script and arguments. Open `make approvals` on the host. Pending variants of the same script and configuration appear together. One confirmation covers only the listed argument combinations. Retry after approval. Changes to the script snapshot or new arguments require review.

Only the service image is used. Service environment variables, dependencies, volumes and networks are omitted. The broker runs a disposable non-root container offline with a read-only source snapshot and a 60-second wait limit. The wrapper sends up to 5 MiB of PHP files under the source directory, excluding hidden paths, vendor, node_modules, target and build. Keep credentials out of these files. Each output stream is limited to the last 64 KiB.

### Compatibility limits

- The sandbox wrapper uses the Docker Compose plugin to render configuration. The broker reconstructs a constrained Compose project and uses Compose for execution. Use global `-f`, `-p`, `--profile`, `--env-file` or `--project-directory` before the subcommand. Startup is detached. Use a dedicated test file if the original stack needs unsupported settings.
- Each project has one isolated network. Supported features include service dependencies, health checks, completed init jobs, named volumes and read-only workspace file snapshots. Use a numeric non-root UID:GID. The default is `1000:1000`. Restart policies are forced off. Custom routing, outbound networks, privileged features, host paths and arbitrary exec are unavailable.
- Use explicit tags or SHA256 digests on Docker Hub, Quay or GHCR. A change to a command, entrypoint, test environment value, health check, untrusted build input or mounted snapshot needs approval. Use disposable test values. The full approved request is private to the broker.
- Builds use one offline stage with an approved digest-pinned base. Stage a clean context under `/workspace` with a Dockerfile and precompiled artifacts. The raw limit is 256 MiB per service and 2,048 files, including a Dockerfile of at most 5 MiB. Above 5 MiB the client transfers artifacts as verified 1 MiB chunks. The project manifest still has an 8 MiB encoded limit. See [supported build operations](sandbox/sandbox-toolchains/SKILL.md#staged-docker-builds).
- Limits are 12 services per project, 24 managed project and Testcontainers instances in aggregate and 64 active port mappings. Project containers use one CPU, 1 GiB memory and 256 PIDs each. Instances expire after four hours. Use separate VMs for mutually untrusted projects.

### Java Testcontainers

The sandbox sets `DOCKER_HOST=tcp://broker:2375` and `TESTCONTAINERS_HOST_OVERRIDE=broker`. The real Docker socket remains private. The broker handles cleanup, so Ryuk and client startup checks are disabled. Use `GenericContainer`, `getHost()`, `getMappedPort()` and an external readiness probe as in [the Java fixture](tests/java/Smoke.java). The standard Testcontainers 2.0.5 single-port readiness check is translated to a broker TCP connection to the approved service port. No command is executed in the container. Tests that use other exec commands, helper containers, fixed host ports or Docker socket mounts need changes.

Exact catalog requests can run immediately. A new image may need an image lookup approval followed by a separate instance approval when the Java client submits its command and environment. Retry the tests after each decision. Image lookup permission alone never authorizes a container.

## Custom allowed images

### Before VM creation

Install PyYAML (`sudo apt install python3-yaml` on Ubuntu). Start with the [example](config/services.example.yaml). Copy it to `config/services.local.yaml` if you do not already have one, or merge the new entry under your existing `services` key.

```yaml
services:
  cache-test:
    image: docker.io/library/redis:7-bookworm
    port: 6379
    memory: 256m
    user: '999:999'
    command: [redis-server, '--save', '', '--appendonly', 'no']
```

Run `make remote`, `make vm-create` or `make cloud-init` for a new VM. The host resolves additional tags with Docker Buildx. For a host without Buildx or for manual `sudo make vm-bootstrap`, use an exact `repository@sha256:…` reference instead. Review the policies and digests before typing `APPROVE`. The seed includes the local definitions and frozen digests, so the guest pulls the approved versions even if tags move. Registry access must work from the guest. Host credentials are never bundled.

The local file is Git-ignored but included in the private seed. Use disposable test data only. Keep deployment credentials and production secrets out of definitions. Changes on your host affect future seeds only.

### Inside a provisioned VM

Run these commands as `vmadmin` in the guest console. Exit the Codex container first.

```sh
sudo sandbox images
sudo sandbox image-add
sudo sandbox images
sudo sandbox image-approve
```

The wizard asks for a service name, image, TCP port, memory, UID:GID, environment and command. The last two inputs accept JSON, for example `{"APP_MODE":"test"}` and `["redis-server","--save","","--appendonly","no"]`. Press Enter to keep a default. Use `{}` or `[]` to clear the respective field. Choose a new name if you already provisioned the example.

Changes remain pending until approval. **Finish active work before approving.** Applying a running stack's catalog recreates the broker and Codex containers to refresh policies and proxy exclusions. Workspace and home volumes persist. Changed and removed dependencies lose their disposable data. When the stack is stopped, run `sudo sandbox start` after approval.

```sh
# Edit a local service or refresh a tag, then review and apply.
sudo sandbox image-update cache-test
sudo sandbox image-approve

# Remove a local service and revoke its approval.
sudo sandbox image-remove cache-test
sudo sandbox image-approve
```

In the Codex shell, use `servicectl list`, `servicectl start cache-test`, `servicectl status cache-test`, `servicectl logs cache-test` and `servicectl stop cache-test`. Connect to `cache-test:6379` on the isolated network. The agent has no catalog management API.

### Policy and lifecycle

- [config/services.yaml](config/services.yaml) defines the built-ins. [vm/images.json](vm/images.json) pins their first-boot versions. Local names must be distinct, start with a lowercase letter, end with a letter or digit and use at most 32 lowercase letters, digits or hyphens. Infrastructure names are reserved.
- Required fields are `image`, `port` (1–65535) and `memory` (32m–4096m). Optional fields are `user` (numeric UID:GID, default `1000:1000`), `command` (string array) and `environment` (string values). Quote numeric and boolean environment values. Select an image that runs as a non-root user without additional capabilities.
- Legacy `autostart` fields are ignored. Only the explicit service integration test starts all catalog dependencies.
- Image updates refresh only the selected tag. Built-ins can be refreshed but cannot be removed through the wizard. Configuration cannot grant arbitrary Docker parameters, host mounts, privileged access or published ports.
- For manual installations, use `make images`, `make image-add`, `make image-update NAME=cache-test`, `make image-remove NAME=cache-test` and `make image-approve`. To discard pending edits and resolve every tag from YAML again, run `make resolve-images`. Inspect the full pending snapshot in `config/candidates.json` privately. Approval stores the complete policy in `config/approved.json` and rewrites local additions in `config/services.local.yaml`. Do not edit the generated snapshots.
- Older guests need the updated installer and rebuilt containers. See [upgrading an existing VM](vm/README.md#upgrading-an-existing-vm).

## Review internet access

Sandbox HTTPS connections are denied by default except for the bootstrap hosts in `config/domains.txt`, including `oaiusercontent.com` and all its subdomains for file delivery. A blocked connection queues its registrable domain before DNS resolution. Open `make proxy-requests`, allow the domain and retry. This applies to package registries and GitHub too. Provisioning downloads and broker image pulls use separate, administrator-controlled networking.

An approval covers all paths and subdomains on HTTPS port 443. The proxy uses a bundled Public Suffix List including private suffixes. It counts blocked attempts and retains up to 32 observed hostnames per domain. Denied entries stay denied until restored. Authentication headers still require a separate exact-host rule. Revocation interrupts active tunnels on the next policy check.

```sh
make proxy-requests
make proxy-approve DOMAIN=github.com
make proxy-reject DOMAIN=example.com
make proxy-allowed
make proxy-revoke DOMAIN=github.com
make proxy-audit
```

## Authenticate to an HTTPS site

Run `make remote` once to upgrade an older VM. Finish active work first because this can rebuild the sandbox. Then run these commands on the host in an interactive terminal.

- `make proxy-auth-add` prompts for an exact hostname such as `api.example.com` or `https://api.example.com/`, a header name (default `Authorization`) and a hidden value. Enter the complete value including any scheme such as `Bearer`. Repeat to replace the rule.
- `make proxy-auth-list` shows hostnames and header names only.
- `make proxy-auth-remove` prompts for the hostname and removes its rule.

Use the original HTTPS URL in the sandbox. New requests pick up changes without a restart. After network approval, the proxy replaces the configured header for that exact hostname on **every path**. Subdomains need separate rules. Removing a credential leaves network decisions intact.

The proxy verifies the upstream certificate and terminates TLS for configured hosts. The sandbox includes trust settings for curl, Git, Python, Node.js and Java. Clients that bypass the proxy, pin certificates or use their own trust stores may fail. Authenticated requests use HTTP/1.1 and redirects must use a single-slash absolute path. Use narrowly scoped tokens for trusted services only. See [SECURITY.md](SECURITY.md).

## Manual installation prerequisites

Skip the manual installation if you used the VirtualBox launcher.

Linux, Docker Engine 28+ rootless, Compose v2, cgroup v2 with systemd, Python 3 with PyYAML, GNU Make, outbound internet for initial image pulls/builds. Rootless installation: https://docs.docker.com/engine/security/rootless/. Run every command below as the dedicated account, never sudo. Set a VM disk size/quota and firewall that denies access to host/LAN services (including public IPs that route back to your LAN). Do not mount host directories or secrets. The setup checks rootless mode, not whether the account or VM is actually dedicated.

## Manual installation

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
make stack-remote-start
make stack-remote-status
make stack-remote-pair
```

`make resolve-images` resolves tags to candidate digests on the host. `make approve-images` requires explicit confirmation and stores the exact registry digests; the catalog broker fetches images only when requested. Tags and the selected Codex version are editable by the administrator. The initial base image tags and build dependencies are not fully digest-pinned; review and pin them for a production deployment. Rebuilds can therefore vary. The default Codex version is 0.177.4, matching the previously reported installation, not a claim that it is the latest. If a candidate image or CLI version is unavailable, adjust the catalog or `.env`, then repeat approval/build. Do not approve unknown images blindly.

## Connect from ChatGPT

Use a private terminal for login and pairing. Open Remote in the ChatGPT mobile app with the same account and follow the pairing prompts. Select the sandbox and work under `/workspace`. Try asking Codex to clone a public project over HTTPS, start PostgreSQL with `servicectl`, run integration tests and leave a diff for review. No repository write credentials are provided.

Remote mode replaces the idle Codex container with the foreground `codex app-server --remote-control --listen unix://` process. Pairing uses its local Unix socket. Run `make remote` to upgrade older VMs and retry pairing. The connection goes through the HTTPS proxy. No host ports are published. Enable the rootless Docker user service at boot and user lingering on the VM for unattended reboot recovery. The remote container, proxy and broker use Docker's unless-stopped restart policy. Named volumes preserve login and work. Restarting a container can interrupt active jobs.

- Run `make doctor` after startup. For older installations remove DOCKER_SOCKET from .env and update CODEX_VERSION before rebuilding. Existing home volumes retain their previous configuration.
- `make stack-remote-status` checks local login and control socket connectivity. Confirm connectivity from the app. If pairing fails, check `make stack-remote-help`, account eligibility and proxy policy. Remote container logging is disabled to keep pairing information out of Docker logs.
- `make stack-remote-stop` recreates the idle container and interrupts running work. Use `make codex` for local sessions. `make logout` also signs out locally. Remove the paired machine from your account when retiring it.
- `make stop` disables remote startup and brings down the stack. Use Make for lifecycle operations so the local remote-mode marker and derived socket path are respected.

See [SECURITY.md](SECURITY.md) before granting access.

## Switch development tools

Run `make remote` on the host after finishing active tasks. The first upgrade downloads the runtimes and rebuilds the image. Existing workspace and home volumes are retained.

| Tool    | Default  | Other installed version |
| ------- | -------- | ----------------------- |
| Java    | 21-local | 17-local                |
| Maven   | 3.9.9    | 3.8.7-local             |
| Gradle  | 8.14.3   | 9.2.1                   |
| Node.js | 22.22.3  | 24.15.0                 |
| Python  | 3.12     | 3.13                    |

Interactive Bash loads SDKMAN and nvm. In a script, source the managers first. Run the desired switches and your build in the same shell.

```bash
source /opt/toolchains-init.sh
sdk use java 17-local
sdk use maven 3.8.7-local
sdk use gradle 9.2.1
nvm use 24.15.0
source /opt/python313/bin/activate
```

The installations are read-only. Use `uv venv --python 3.13 .venv` for writable project dependencies. Both supplied Python environments include PyYAML. Tests can execute temporary helpers under the private, size-limited `TMPDIR`. The Docker broker still restricts builds and Compose commands.

Ask Codex to use `$sandbox-toolchains` or read `/workspace/.agents/skills/sandbox-toolchains/SKILL.md`. The launcher preserves an existing skill at that path.

## GitHub CLI

Run `make remote` on the host to upgrade an existing VM. Finish active work first. This rebuilds the sandbox image and preserves the workspace and home volumes.

Inside the sandbox, use `git commit` for local commits and `gh` for GitHub operations. Check the installation without contacting GitHub.

```sh
gh --version
gh pr create --help
```

### Limit GitHub access to selected repositories

1. If you previously used browser login inside Codex, run `gh auth logout --hostname github.com` there and [revoke the GitHub CLI OAuth grant](https://github.com/settings/applications) in your browser. Revocation can also affect your other GitHub CLI sessions.
2. On the host, [create a fine-grained token](https://github.com/settings/personal-access-tokens/new). Choose the resource owner, a short expiration and **Only select repositories**. Grant **Contents** read access for cloning or read and write for pushing. Add **Pull requests** read and write for creating PRs. For issue management grant **Issues** read and write. Leave other optional permissions disabled.
3. Run `make remote` to upgrade an older VM. The upgrade retires broad GitHub rules. Run `make proxy-auth-github` on the host. Enter comma-separated `OWNER/REPO` names and the token at the hidden prompt. Review the list and type `APPROVE`. Repeat to rotate or change repositories.
4. Approve outbound access separately with `make proxy-requests` if needed. Inside the sandbox, use HTTPS and an already pushed branch for PR creation.

```sh
gh repo clone OWNER/REPO
gh pr list --repo OWNER/REPO
gh pr create -R OWNER/REPO --head feature --base main --title "Change" --body "Details"
```

The host queries GitHub over HTTPS, rejects extra private repositories reported by the API and checks each selected name. Public metadata alone cannot prove token access. GitHub does not expose the token's selection setting here. Verify **Only select repositories** yourself. The proxy also checks each request against the exact names. Review access after a transfer or rename.

The token travels over pinned SSH on stdin and persists in the private VM rules volume until removed or the VM is destroyed. Use `make proxy-auth-github-list` to inspect names and `make proxy-auth-github-remove` to remove both rules. Revoke retired tokens on GitHub separately. Every sandbox process can exercise these permissions. Local commits require no token.

With enrollment enabled, the sandbox gh wrapper supplies a placeholder and uses Git HTTPS or REST for the commands above. Run each command with `--help` for supported flags. Other commands pass through to gh. Global GraphQL requests and unrelated writes are blocked. Only selected Git smart HTTP requests, repository metadata and simple REST reads, PR creation and the issue operations below receive credentials. Public reads remain anonymous outside the selection. Git LFS and commands requiring GraphQL are unsupported.

Use `gh api` for issue writes. The standard `gh issue` commands can require GraphQL. Use the actual selected repository and issue number.

```sh
gh api repos/OWNER/REPO/issues -X POST -f title="Bug" -f body="Steps"
gh api repos/OWNER/REPO/issues/123/comments -X POST -f body="Update"
gh api repos/OWNER/REPO/issues/123 -X PATCH -f body="Revised description" -f 'labels[]=bug'
gh api repos/OWNER/REPO/issues/123 -X PATCH -f state=closed
gh api repos/OWNER/REPO/issues/123 -X PATCH -f state=open
```

Labels replace the entire list. Comments also work on pull requests. The proxy verifies issue numbers before edits and rejects pull request edits, deletes, merges and unsupported fields. Every sandbox process can use allowed writes on selected repositories if the token grants access.

### Bubblewrap cannot create a namespace

If Codex reports `bwrap: No permissions to create a new namespace`, run `make vm-ssh` on the host. If you land at the vmadmin prompt, run `sudo sandbox shell`. Run these checks inside the container.

```sh
true
cat /proc/sys/kernel/unprivileged_userns_clone
unshare -Ur true
python3 -I /opt/workspace.py probe
```

If the ordinary shell works but the namespace checks fail, Codex may be blocked before it starts the requested command. The VM can report `1` while Docker seccomp or Ubuntu AppArmor still restricts nested namespaces. The message alone cannot identify the enforcing policy. Keep isolation enabled. Avoid changing sysctls, adding privileges or exposing the Docker socket. Image and domain approvals have no effect on namespace creation.

Codex already includes Bubblewrap. In an offline disposable container using this image, narrowly allowing namespace creation moved the failure to mount propagation. Allowing that operation moved it to mounting a temporary filesystem. A container-wide [Docker seccomp](https://docs.docker.com/engine/security/seccomp/) exception would also apply to project processes. [Kernel seccomp filters](https://docs.kernel.org/userspace-api/seccomp_filter.html) cannot inspect the mount path or filesystem type strings. The managed launcher uses Docker defaults unless the administrator enables the reviewed profile.

For immediate verification, the operator can review and run a trusted project command manually in the ordinary sandbox shell. This uses the VM and container restrictions without the additional Codex workspace isolation. Instructions help an agent report the blocker but cannot grant kernel permissions.

### Disposable Compose tests

Use a stable, unique project name starting with `disposable-` for test stacks. Use prebuilt images, numeric nonroot users and a dedicated approved test service instead of shell exec. Run `docker compose -p disposable-example up -d`, then `docker compose -p disposable-example wait tests` for the service exit code. Always run `docker compose -p disposable-example down --volumes --remove-orphans` in cleanup. This removes broker-owned volumes declared by that project. Ordinary down preserves volumes. The wrapper accepts `up -d --build` with the same approved offline snapshot cache as `up -d`.

Review the [Bubblewrap permissions and risks](tools/bwrap/README.md) before enabling the profile. It permits additional namespace and mount operations for every process in the Codex container. Keep `workspace-write` enabled. Run these commands on the host.

```sh
make remote
make vm-bwrap-enable
make workspace-status
```

The enable command runs a disposable offline test before recreating only Codex. It checks the live shell and protected files, and restores Docker defaults on activation failure. The setting persists across managed restarts. Run `make vm-bwrap-disable` to restore Docker defaults. Both changes interrupt active Codex tasks. Reconnect in ChatGPT Remote afterward.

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

Services: PostgreSQL at postgres:5432 (test/test, database test), Redis at redis:6379, Keycloak at keycloak:8080 (admin/test), WireMock at wiremock:8080. Disposable test credentials only. Service data is disposable and containers expire after four hours. The broker retries cleanup every 30 seconds while running. `make stop` removes broker-managed services before bringing down Compose; workspace/home named volumes persist. Back up or export workspace data deliberately. `docker compose cp` is an administrator operation, not accessible to the agent. `make status`, `make logs`, `make shell`, `make unit-test` are also available. See [custom allowed images](#custom-allowed-images) to manage approved services. To update Codex, stop, change CODEX_VERSION in .env, rebuild and start. Review changes first.

## Security model and limitations

- Codex is non-root, has no Docker socket, no host mounts, no capabilities, no privilege escalation, read-only root filesystem, bounded CPU/RAM/PIDs. Workspace and home are writable named volumes. Agent code may read/modify its own authentication state, so use a separate account/short-lived credentials where possible. No confidential files should be placed in the sandbox.
- The broker alone receives the Docker socket. Its catalog API uses bodyless requests on port 8080. The restricted client API on port 2375 accepts structured requests on the private control network. Anyone in the sandbox can control approved projects. See [security boundaries](SECURITY.md).
- Isolated Docker bridge gateway mode removes the host bridge address; the agent has no ordinary internet-facing network. Only the proxy has an uplink. The proxy permits HTTPS CONNECT to configured domains on TCP 443, resolves IPv4 and rejects non-global addresses, connects to the checked address, and does not permit raw HTTP. It inspects TLS only for authentication rules. It cannot prevent exfiltration to permitted destinations, or provide a comprehensive DNS/traffic security guarantee. DNS, proxy bypass behavior, and network isolation require testing on the target engine. Add an independent VM firewall and outbound DNS controls for a stronger boundary. Git over SSH is not enabled; use HTTPS. Maven proxy settings and HTTPS package registries are included. Review blocked domains with `make proxy-requests`. Never attach the agent to uplink.
- Resource controls do not impose a storage quota. Set a VM disk quota; persistent volumes and image-created anonymous volumes can grow. Containers can communicate within their shared service network. Rootless Docker shares the host kernel, so use a dedicated VM for hostile code.
- Codex uses the native `workspace-write` sandbox. If Bubblewrap cannot create a namespace, see the diagnostic below.

## Validation

Run `make check` for static, unit and configuration checks. On the dedicated deployment account, `make security-test` checks the core isolation boundaries without pulling any test service. Use `make service-test` explicitly to exercise all catalog services. `make compose-test` needs operator approval on the first run. `make testcontainers-test` compiles and runs the Java fixture against two isolated Redis containers. These integration commands affect running test workloads.

For remote acceptance, start a harmless timed task writing a file under /workspace, disconnect the phone for over five minutes, then reconnect and verify the result. Restart the proxy and verify a new task works. Reboot the VM and repeat. Finally run `make logout` and confirm remote execution stops. These checks require a live account and a dedicated VM.

## Formatting and validation

Run `make help` for the grouped command list. The default target remains `setup`.

| Command             | Purpose                                                                  |
| ------------------- | ------------------------------------------------------------------------ |
| `make format`       | Apply formatting to eligible source files                                |
| `make format-check` | Report files that need formatting without writing them                   |
| `make format-build` | Build the pinned Linux amd64 formatter image                             |
| `make lint`         | Run Ruff diagnostics and Bash syntax checks without fixes                |
| `make secret-scan`  | Scan publishable repository files                                        |
| `make check`        | Run formatting, lint, unit tests, secret scanning and Compose validation |

The first run builds a local image using Docker. Later runs reuse it until a tool input changes. The formatter runs offline with a read-only root filesystem. Only selected file contents cross standard input and output. Python 3, Git, Make and Docker are sufficient for formatting a checkout. CI selects the runner daemon with `FORMAT_DOCKER_HOST`. Sandbox lifecycle commands always use rootless Docker.

The selection includes tracked and non-ignored untracked sources. Private deployment paths, local environment overrides, generated approvals, symlinks and binary files are excluded. Review new sources before formatting. Unknown text formats are reported. The formatter and secret scan require this Git checkout. They are excluded from guest deployments and never run against sandbox projects. Run formatting before committing so CI sees the same contents.

Ruff formats Python including `sandbox/servicectl`. shfmt handles Bash, dockerfmt handles Dockerfiles, Taplo handles TOML and Prettier handles YAML, Markdown, JSON and XML. Plain text and systemd files get whitespace cleanup. Makefile normalization preserves recipe tabs and significant trailing spaces. A changed snapshot must produce identical output on the next pass before any source files are updated.

For a read-only VM startup report, run `make vm-diagnose`. See [startup recovery](vm/README.md#startup-recovery) for automatic repair and troubleshooting.

## Browser tests

Run `make remote` on the host. The first launch provisions the browser worker.
An empty workspace can run browser diagnostics before cloning a project.
The browser installation does not change Docker's default seccomp profile.
If a new Codex installation needs the reviewed Bubblewrap exceptions, follow
[the separate operator setup](#bubblewrap-cannot-create-a-namespace) first.

The managed Ubuntu 24.04 AMD64 Codex image
installs Node 22.22.3 and Playwright 1.64.1 in the build. Its official
`install --with-deps --only-shell chromium` step installs Linux libraries, fonts,
Chrome Headless Shell 156.0.8078.4 (1248) and FFmpeg (1013). The CLI lives in
`/opt/playwright/node_modules/playwright/cli.js`. The image sets
`PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright`. Rebuilding restores that read-only
tree independently of the persistent home volume.

From a checkout with matching dependencies installed in the root or `e2e/`:

```bash
sandbox-e2e list
sandbox-e2e doctor
sandbox-e2e test
sandbox-e2e report
```

The runner uses the project's local Playwright and its existing `run-tests.mjs`
when present. Run only trusted projects with disposable data and approved service
endpoints. Discovery loads project code. It uses the list reporter. The test
runner directs supported reporters to `~/.cache/playwright-runtime` via
`PLAYWRIGHT_OUTPUT_DIR`, `PLAYWRIGHT_HTML_OUTPUT_DIR` and
`PLAYWRIGHT_JUNIT_OUTPUT_FILE`. Keep reports private. The wrapper honors project
environment variables and leaves application source unchanged. The project must
support Playwright's connection environment and report paths.

Use `make browser-check` on the host to test inside an ephemeral workspace-write
Codex thread. Direct shell commands have different file permissions.
The writable home directories added to the standard policy are `~/.npm`,
`~/.m2/repository`, `~/.cache/ms-playwright` and `~/.cache/playwright-runtime`.
Custom policies are preserved. Add only those directories to custom writable
roots if needed. Run `sandbox-e2e install` from the directory containing the
additional project CLI to populate the user cache. Select that cache explicitly
with `PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright"`. The isolated
worker requires its matching Playwright version.

Browser sessions use a separate Ubuntu 24.04 VirtualBox worker, created on demand
through the host relay started by `make remote`. Reserve 3 GiB RAM, 2 CPUs and a
12 GiB dynamically allocated disk. Keep host loopback TCP port 2298 free.
The worker uses a separate pinned SSH key and a forced socket command. One
browser session is available at a time. The server launches Chromium with
`chromiumSandbox: true` as a non-root user in a private network namespace.
The runner forwards only loopback TCP ports 8080 and 9000 for local test proxies. The doctor uses a separate ephemeral probe. Do not run sensitive
listeners there. Stop test stacks after use. The relay requests VM shutdown
after two idle minutes. There is no unsandboxed fallback.

The dependency defaults allow HTTPS on the exact names `cdn.playwright.dev`,
`storage.googleapis.com`, `archive.ubuntu.com`, `security.ubuntu.com`,
`registry.npmjs.org` and `repo.maven.apache.org`. This includes all paths on
those shared hosts. Other redirects still need review in `make proxy-requests`.
The rootless Docker daemon resolves and pulls
`mcr.microsoft.com/playwright:v1.64.1-noble` through the existing digest approval
workflow. Run the intended operation first. Use `make approvals` on the host
when an ID appears. The Playwright client does not need the MCR image for
discovery. Never give the sandbox registry credentials.

### Prebuilt application images and fixtures

For multi-stage or network-dependent application builds, use an operator-owned
Compose profile outside the checkout, under `/workspace`. Supply approved
digest-pinned images and a minimal staged fixture directory. Example:

```yaml
name: disposable-browser
services:
  app:
    image: ${TEST_APP_IMAGE:?supply an approved image digest}
    user: '1000:1000'
    expose: ['8080']
    volumes:
      - ./fixtures/public:/app/fixtures:ro
```

Use `docker compose -f /workspace/profiles/browser.yaml up -d`, inspect
`ps` for mapped broker ports, then configure the project's local test proxy to
use those endpoints. Run `down` with the same file when finished. Keep the
profile and fixtures local and free of private data. The broker reconstructs
one isolated project network. Split stacks that require distinct networks into
separate reviewed projects and use scoped ports. Root jobs, custom IPAM,
arbitrary Compose run commands and writable host mounts remain unavailable.

Read-only fixture mounts transfer 1 MiB SHA256-checked chunks (16 MiB per file,
64 MiB per snapshot, 5,000 files). The approval covers the manifest and target.
The private chunk store is capped at 512 MiB. No host paths reach the daemon.
Use only reviewed, clean inputs. Hidden files, symlinks, common credential
paths and generated dependency trees are rejected. Offline build contexts have a separate 256 MiB limit per service. Contexts with ignore rules require explicitly staging allowed
files or selecting prebuilt images. Never stage entire repositories.

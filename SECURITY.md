# Security model

Use one disposable VM, one dedicated non-sudo account, one rootless Docker daemon and one trusted operator. Keep personal files, production credentials and private networks out of the VM. Enforce LAN, metadata, DNS and storage restrictions separately at the VM boundary.

Only the broker receives the Docker socket. Treat broker compromise as control of that daemon. The control network is the authorization boundary. Anyone in the sandbox can manage the approved services and read their logs. Review image provenance and digests before approval. Build dependencies and base tags can change.

The operator SSH key grants access to sandbox administration including domain decisions and credential enrollment. Protect the entire private VM state directory. Rotate an exposed console password with `make vm-rotate-password`. If interrupted, retry the same command to reconcile the private pending password. Other sudo operations still require authentication.

The proxy permits the configured bootstrap hosts, the oaiusercontent.com domain and its subdomains, and approved registrable domains including their subdomains. A domain can include unrelated tenants. Review broad permissions carefully. The audit and domain store is private to the proxy volume. The HTTPS proxy tunnels ordinary allowed domains unchanged. For exact authentication rules it decrypts requests, checks TLS SNI and HTTP Host against the CONNECT destination, verifies upstream TLS and replaces one header. Allowed sites can receive uploaded data. Any sandbox process can use a generic rule across the entire hostname. GitHub enrollment restricts injection to selected repository routes and requires a fine-grained token. GitHub controls actual permissions. Check the selection and expiration at issuance. Removing a proxy rule does not remove independent credentials previously stored in the workspace or home. A service that reflects headers can expose the token to the sandbox.

Credentials and host certificates live in private Docker volumes inside the VM. The proxy reads these files. Only the network-disabled enrollment job mounts the CA signing key. Codex receives public trust material read-only. Trust the VM administrator, Docker daemon, proxy and volume backups accordingly. Removing a rule cannot revoke a token at its issuer or cancel requests already sent. Keep private hostnames out of the public policy. Repository instructions and prompts cannot enforce access controls.

## Account safety

Use a dedicated account. The persistent home contains sensitive authentication data. Same-user code can read or alter it. A malicious dependency could steal it through an allowed destination. Avoid running untrusted projects with a valuable account. Never mount host home directories, credential stores or SSH agents. Keep pairing codes private.

If compromise is suspected, isolate the VM, revoke account sessions and pairing from a trusted device, rotate exposed credentials and rebuild from reviewed sources. Treat persisted files as untrusted.

## Publication and reporting

Run make check and inspect staged changes and Git history before publishing. The scanner checks common secret patterns in working files and cannot certify a repository or its history. Never publish home volumes, transcripts, local overrides or real service credentials. The example database passwords are disposable fixtures.

Report vulnerabilities privately through the repository security advisory channel if available, or contact the maintainer privately. Include sanitized reproduction steps and versions. Omit tokens, pairing codes and confidential logs.

## VM provisioning

Only provision a fresh dedicated guest from administrator-reviewed sources. Keep the operator account, VM disks, seed media and password hashes private. The sandbox account controls its rootless daemon and deployment files. Never execute files from its writable directory as root. Apply independent hypervisor or provider egress rules for local services reachable via public addresses. See [guest instructions](vm/README.md).

## Custom dependency policy

Treat the VM administrator and the dedicated guest account controlling rootless Docker as trusted operators. The catalog API checks a read-only snapshot of approved service definitions and image digests. Policy changes require a fresh approval. A digest identifies image content and does not establish safety. Review upstream provenance and runtime requirements before approval. Custom services share the internal test network. Keep private credentials out of configuration, seed media, logs and service commands. The local YAML and approval snapshots can contain test environment values even when the approval summary hides them.

## Host Remote launcher

Keep the entire `.vm/` directory private. Automated VM creation stores the dedicated SSH key and console recovery password there. Access to these files gives administrative access to the guest. The initial SSH host key comes from the guest's VirtualBox serial channel. Verify the fingerprint through the console for older guests.

The launcher lets vmadmin run the four fixed Remote commands as sandbox through a root-owned helper. Installing it or recovering a failed first boot on an existing VM uses administrator privileges. Review the host checkout before launching. The guest runs builds and service checks as sandbox. Protect login and pairing codes shown in the terminal. The local process check cannot verify account pairing.

## Project Docker API

The broker listens on the private control network. It reconstructs operations from a limited set of Docker API fields and runs Compose from a newly generated configuration. The Codex CLI wrapper and project files are untrusted. Only the broker mounts the daemon socket. Never publish its control ports. The broker joins project networks for TCP forwarding. The client API and mapped ports bind to its control address.

This is one administrative trust domain. A project name or a Testcontainers session label helps avoid collisions and does not authenticate a user. All code running in Codex can request, inspect, stop and read output from authorized services. Projects can leave data in named volumes. Use different VMs across trust boundaries.

Treat approval as permission to run code, including shell commands, health checks, build instructions and scripts. Review input files against snapshot hashes. Do not use production credentials. Summaries redact environment values and some sensitive arguments but arbitrary commands, paths and logs may contain secrets. The private decisions volume contains complete inputs, including snapshots and environment values. Deleting a policy removes its authorization. It does not securely erase volumes, build caches or journal pages.

Builds run on the dedicated rootless daemon with networking disabled for build commands. Image resolution and pulls still use daemon networking. Only a single offline stage is supported. Input snapshots include all submitted files regardless of .dockerignore. Limits on active containers, port mappings and pending requests do not replace VM disk quotas. Monitor persistent data and use a disposable VM.

# Security model

Use one disposable VM, one dedicated non-sudo account, one rootless Docker daemon and one trusted operator. Keep personal files, production credentials and private networks out of the VM. Enforce LAN, metadata, DNS and storage restrictions separately at the VM boundary.

Only the broker receives the Docker socket. Treat broker compromise as control of that daemon. The control network is the authorization boundary. Anyone in the sandbox can manage the approved services and read their logs. Review image provenance and digests before approval. Build dependencies and base tags can change.

The HTTPS proxy allows connections to listed domains. Allowed sites can receive uploaded data, and the proxy cannot inspect encrypted traffic. Keep private hostnames out of the public policy. Repository instructions and prompts cannot enforce access controls.

## Account safety

Use a dedicated account. The persistent home contains sensitive authentication data. Same-user code can read or alter it. A malicious dependency could steal it through an allowed destination. Avoid running untrusted projects with a valuable account. Never mount host home directories, credential stores or SSH agents. Keep pairing codes private.

If compromise is suspected, isolate the VM, revoke account sessions and pairing from a trusted device, rotate exposed credentials and rebuild from reviewed sources. Treat persisted files as untrusted.

## Publication and reporting

Run make check and inspect staged changes and Git history before publishing. The scanner checks common secret patterns in working files and cannot certify a repository or its history. Never publish home volumes, transcripts, local overrides or real service credentials. The example database passwords are disposable fixtures.

Report vulnerabilities privately through the repository security advisory channel if available, or contact the maintainer privately. Include sanitized reproduction steps and versions. Omit tokens, pairing codes and confidential logs.

## VM provisioning

Only provision a fresh dedicated guest from administrator-reviewed sources. Keep the operator account, VM disks, seed media and password hashes private. The sandbox account controls its rootless daemon and deployment files. Never execute files from its writable directory as root. Apply independent hypervisor or provider egress rules for local services reachable via public addresses. See [guest instructions](vm/README.md).

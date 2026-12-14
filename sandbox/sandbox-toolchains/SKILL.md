---
name: sandbox-toolchains
description: Select installed Java, Maven, Gradle, Node.js or Python versions and troubleshoot bwrap namespace errors and build or test failures in the sandbox workspace.
---

Inspect project version constraints, wrapper properties and lockfiles before choosing a runtime. Check the first failing command separately. Avoid changing project requirements to match the image.

For each noninteractive Bash command that switches runtimes, source the managers and run the test in that same shell. Select only the versions the project needs.

```bash
source /opt/toolchains-init.sh
sdk use java 17-local
sdk use maven 3.8.7-local
sdk use gradle 8.14.3
nvm use 24.15.0
java -version
mvn -v
gradle --version
node -v
```

Other installed choices are Java 21-local, Maven 3.9.9, Gradle 9.2.1 and Node 22.22.3. Use session-local switches. The installation directories are read-only.

System Python 3.12 and /opt/python313/bin/python include PyYAML. For a writable project environment use `uv venv --python 3.13 .venv`, activate it and install the project's declared dependencies. Verify `python3 -c 'import yaml'` in the selected environment.

Use the supplied TMPDIR for executable test fixtures. For failures involving Docker, check whether a test double ran before diagnosing broker permissions. Only the isolated Compose run form with --rm --no-deps, one read-only PHP source tree and --entrypoint php followed by the service and -n script is supported. Report pending approvals and unsupported operations separately. Do not weaken isolation or request the daemon socket.

## Bubblewrap namespace errors

If you see `bwrap: No permissions to create a new namespace`, Codex may have failed to start its inner sandbox before the requested command ran. This workspace already runs inside a restricted container in a VM. Report the blocked command and mark its result unverified. If a simple command fails the same way, stop retrying shell commands. Continue only with available permitted tools.

Do not change sysctls, disable sandboxing, request privileged Docker access or weaken seccomp or AppArmor. Docker image and network approvals cannot fix this error. The operator can verify the issue from the sandbox shell with `python3 -I /opt/workspace.py probe`.

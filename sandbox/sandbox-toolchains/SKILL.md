---
name: sandbox-toolchains
description: Use for Docker broker approvals, Compose, Testcontainers, Playwright browser tests, sandbox toolchain selection and Bubblewrap errors.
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

## Browser testing

From the checkout use `sandbox-e2e doctor`, `sandbox-e2e list` and `sandbox-e2e test`.
Use `sandbox-e2e report` to locate reports. Browser binaries are managed in
`/opt/ms-playwright`. Never disable Chromium sandboxing. Report blocked checks to
the operator. Use broker-approved service endpoints and disposable test data.

## Docker broker approval workflow

- Attempt the intended permitted startup or image build first. The broker generates requests automatically. Do not ask for approval in advance.
- When the broker returns `Approval required: <ID>`, immediately tell the operator the exact ID, affected service, image and purpose. Keep a list of outstanding commands and their original configuration.
- Wait for operator confirmation before retrying. Continue independent work while waiting.
- Treat “approved”, “everything approved”, “all approved” and equivalent confirmations as authorization to retry all outstanding requests. Retry each original command unchanged without asking again.
- If the operator reports an empty queue, missing request or expired request, retry the intended command once to regenerate it. Immediately report the returned ID, even if it matches the previous one. Wait again if approval is required.
- Reuse approved configurations. A changed image, command, argument, fixture or build context can produce a new request.
- Never approve your own requests, modify the broker, bypass policy or weaken sandbox restrictions.
- Report unsupported operations, invalid configuration and application startup failures as technical problems. Approval cannot fix them.
- Verify actual service readiness after startup. Stop disposable services after testing.

## Staged Docker builds

Use `docker compose -p PROJECT -f /workspace/STAGE/compose.yml up -d` to request a build and start. Standalone `docker compose build` is unsupported. Precompile dependencies and application artifacts in the sandbox. Copy only reviewed public runtime files and a Dockerfile into a clean context under `/workspace`, such as `context/quarkus-app/` and `context/Dockerfile`. Keep Compose configuration outside that directory. Stage copies outside generated directories such as `target`, `build`, `dist` and `node_modules`. Exclude Git metadata, hidden paths, credentials, private keys, symlinks, hard links and special files. Contexts containing `.dockerignore` are rejected. Inspect packaged artifacts for embedded secrets.

- Each service may supply 256 MiB of raw build files in total, including the Dockerfile, with at most 2,048 files. The Dockerfile remains inline and may be up to 5 MiB. Contexts above 5 MiB transfer other files in SHA256-verified 1 MiB chunks. The encoded project request still has an 8 MiB limit. The shared chunk store holds 512 MiB and 10,000 chunks.
- Read-only fixtures retain their 64 MiB snapshot, 16 MiB file and 5,000 file limits. PHP probes retain the 5 MiB source cap.
- Use one `FROM` with an explicit tag or digest, for example `FROM eclipse-temurin:21-jre`. Operator approval pins the base digest. A missing approved base can be pulled before the build. Build steps have no network access. Use single-line `RUN`, `COPY`, `WORKDIR`, `USER`, `EXPOSE`, `ENTRYPOINT`, `CMD` and `ENV`. No multi-stage builds, instruction flags, continuations, heredocs, `ADD`, ONBUILD bases or host mounts.
- Keep the Compose project and service names stable across rebuilds. The staging parent may change. A changed artifact normally changes the request. After an operator trusts a literal COPY directory with T in make approvals, only compiled .jar, .class, .war, .ear, .so, .dll, .wasm and .exe files there can vary. Use the default Dockerfile with no RUN and simple non-overlapping COPY sources. Keep all other files and runtime settings fixed. Never rename files to evade approval. Report pending IDs immediately and follow the approval workflow above. Check `ps`, `logs` and the real readiness signal. A one-shot smoke test may exit successfully. Clean up the disposable project with the same project and file options followed by `down`.

# Bubblewrap profile review

The optional profile targets managed Linux x86-64 VMs running Codex CLI 0.177.4 with bundled Bubblewrap. The [JSON array](extra-rules.json) contains **only additions** to Docker’s resolved default seccomp profile. Never use it as a standalone profile.

On the host, use `make remote` to update the launcher. Run `make vm-bwrap-enable` to test the profile offline and apply it to the Codex container. Run `make vm-bwrap-disable` to remove it and recreate Codex under Docker defaults. Both operations interrupt active Codex tasks. The generated profile stays in the VM outside the workspace and persists across managed restarts. After Docker upgrades, disable and re-enable to rebuild from the new defaults. Review changes to this rule list before re-enabling.

## Permissions under review

Each comparison matches one exact numeric argument. These are the surviving rules after trying to remove each proposed addition from the test fixture.

| Syscall    | Argument     | Allowed values in hex            | Purpose                                                                                |
| ---------- | ------------ | -------------------------------- | -------------------------------------------------------------------------------------- |
| clone      | flags (0)    | `0x38020011`                     | User, PID, IPC and mount namespaces with SIGCHLD                                       |
| unshare    | flags (0)    | `0x10000000`                     | User namespace                                                                         |
| pivot_root | unrestricted | —                                | Switch to the assembled filesystem root                                                |
| umount2    | flags (1)    | `0x2`                            | Detach old root                                                                        |
| mount      | flags (3)    | `0x8c000`, `0x4c000`             | Recursive slave and private propagation with MS_SILENT                                 |
| mount      | flags (3)    | `0x6`, `0xa`                     | Filesystem mounts with nosuid and either nodev or noexec                               |
| mount      | flags (3)    | `0xc0edd000`, `0xd000`           | Recursive bind mounts                                                                  |
| mount      | flags (3)    | `0x9027`, `0x209027`, `0x20902f` | Read-only bind remounts with nosuid and nodev, with variations for relatime and noexec |
| mount      | flags (3)    | `0x209026`                       | Writable bind remount with nosuid, nodev and relatime for Docker volumes               |

**Risk.** These additions apply to every process in the Codex container. Seccomp cannot verify a filesystem type, path or calling executable from these flags. A process launched through Codex successfully ran `unshare -U true`. The two active seccomp filters, zero effective capabilities and no-new-privileges did not prevent that. User namespaces increase kernel attack surface. No equivalence to the original restrictions is claimed. Different kernels, architectures, mount options or Codex versions require retesting. The offline probe has no external network. The activation check runs in the managed container.

## Reproduction

Run `bash tools/bwrap/check.sh` as the rootless Docker owner in a trusted checkout on a test machine with the sandbox stack running. The check reads the running Codex image ID and resolved OCI seccomp section. Only the seccomp section is copied. It never uses the live workspace, home, proxy rules or Docker socket as container mounts. The test container has no external network, uses fresh anonymous Docker volumes for the home and workspace plus temporary filesystems for scratch space, runs as UID 1000 and is removed on exit.

The [probe](probe.py) creates synthetic instructions, a project skill and a Git checkout. It opens two ephemeral app-server threads without sending model prompts. It verifies the default directory and an explicit scratch directory, uses each thread's workspace-write policy for shell execution, checks instruction reads and skill discovery, and verifies allowed and denied writes. It reports whether another user namespace can be created. Successful execution proves compatibility for this fixture only.

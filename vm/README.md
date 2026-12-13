# Ubuntu Server 26.04 LTS guest

Use a fresh dedicated amd64 VM on a network that cannot reach sensitive systems. The installer changes firewall and Docker settings system-wide. Keep the existing desktop stack separate. The default VM uses 4 vCPUs, 16 GiB RAM and an 80 GiB dynamic disk. The development container retains its tested Ubuntu 24.04 base.

## VirtualBox on Linux

Install VirtualBox 7 with its working kernel driver, Python 3, OpenSSL, curl, gpgv, ubuntu-keyring, qemu-utils and genisoimage. Use a graphical session. For overrides copy vm/config.example.env to vm/config.env. This local file is sourced as trusted shell code.

Run `make vm-create` as your desktop user. Enter a unique console password privately. The installer verifies the Ubuntu cloud image signature and digest, creates a NAT guest with no forwarded ports or shared folders, attaches a NoCloud seed and opens the console. The seed includes a salted password hash and selected repository files. Protect the entire .vm directory, including backups. A new guest receives a snapshot of the current source, including uncommitted changes. Review it first.

Log in as vmadmin, run `cloud-init status --wait --long` and inspect /var/log/cloud-init-output.log if installation fails. The installer copy is /root/provision. Retry with `sudo bash /root/provision/vm/bootstrap.sh`. Keep that copy under administrator control.

Use `make vm-status`, `make vm-stop` (ACPI shutdown), `make vm-start` (headless), and `make vm-console` (separate UI). After shutdown `make vm-destroy` requires the exact deletion confirmation. It deletes the VM, workspace and local state. Back up work first. Cancelling the password prompt or interrupting the download allows an immediate retry with `make vm-create`. Empty directories left by older versions are removed automatically. If a nonempty directory lacks a machine ID, inspect the files and VirtualBox registry before moving it aside. The destroy command preserves those files.

## Proxmox or cloud guest

Start from a fresh Ubuntu Server 26.04 LTS amd64 guest with systemd, systemd-resolved stub DNS, public HTTPS and console access. Use a full VM with at least two CPUs, 8 GiB RAM and 16 GiB free disk space. Prefer the defaults above for integration tests. Make caps Codex at four CPUs or the number available to the guest, whichever is smaller. Keycloak can take several minutes on a two-CPU guest. Disable host shares, clipboard, USB and forwarded ports. Use the provider console. The default firewall blocks new SSH sessions. For key-only SSH administration, first configure sshd for keys only and put one trusted IPv4 source CIDR in /etc/codex-sandbox/ssh-source as root. The installer restricts SSH to public keys, denies root and sandbox logins over SSH and disables TCP and agent forwarding. Verify console recovery before changing firewall rules.

Copy a reviewed checkout to a directory controlled by the administrator. Install make and python3 if absent. From that directory run `sudo make vm-bootstrap`. The installer rejects physical machines, other OS releases and existing Docker deployments on first install. For external NoCloud provisioning run `python3 vm/seed.py PRIVATE_DIRECTORY` locally in a private directory and supply the resulting user-data and meta-data to a trusted NoCloud datasource. The YAML template alone is incomplete.

## First use

From the administrator console run `sudo -iu sandbox`. The account has a locked password and no sudo group membership. Run these commands in its login shell.

```sh
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
cd /opt/codex-sandbox
make vm-doctor
cat config/candidates.json
# Review the exact images and provenance before approval.
make approve-images
make start
make vm-security-test
make login
make remote-start
make remote-pair
```

Login and remote mode are optional. Approval, login and pairing remain interactive. The VM user service restores a previously started deployment without rebuilding. Use `make remote-stop` to return to local mode and `make stop` to disable restoration. Allow time for rootless Docker to finish starting after reboot, then check `make status` and, when enabled, `make remote-status`. Restart failed restoration with `systemctl --user restart codex-sandbox`. Inspect `journalctl --user -u codex-sandbox`. Rootless Docker uses bounded logs. Review persistent workspace and image disk use separately.

## Boundaries and maintenance

The guest firewall drops unsolicited inbound connections, forwarded packets, external IPv6 and private IPv4 destinations except DHCP, resolver DNS and explicitly allowed SSH responses. Public web traffic and time synchronization remain available to the guest. The proxy controls sandbox HTTPS. Use hypervisor rules to block any public IPs that route back into your LAN. Verify isolation from your actual network, including a known listening LAN endpoint. Connection failures alone cannot prove filtering. Firewall rules are in /etc/codex-sandbox/firewall.nft. Inspect with `sudo nft list table inet codex_vm` from the administrator account.

Ubuntu unattended security updates are enabled. Schedule reboots and Docker package updates separately. Re-run the installer from a trusted copy to refresh deployed sources. It preserves local approvals, .env, login and workspace volumes. Stop before updating and rebuild with `make start`. Never run a privileged installer or sudo make from the sandbox-writable deployment directory. See [security guidance](../SECURITY.md) for credential risks.

# Ubuntu Server 26.04 LTS guest

Use a fresh dedicated amd64 VM on a network that cannot reach sensitive systems. The installer changes firewall and Docker settings system-wide. Keep the existing desktop stack separate. The default VM uses 4 vCPUs, 16 GiB RAM and an 80 GiB dynamic disk. The development container retains its tested Ubuntu 24.04 base.

## VirtualBox on Linux

Install VirtualBox 7 with its working kernel driver, Python 3 with PyYAML, OpenSSL, curl, gpgv, ubuntu-keyring, qemu-utils, genisoimage and openssh-client. A graphical session is useful for manual console access. For overrides copy vm/config.example.env to vm/config.env. This local file is sourced as trusted shell code.

### Automated Remote launcher

Run `make remote` on the host. A fresh automated VM uses its own Ed25519 key, even if a key is configured for manual creation. The guest sends its public host key over VirtualBox COM2 during first boot. The launcher pins it in the VM's private known_hosts file and connects over loopback. A changed key stops the connection. Inspect the console before trusting any replacement.

The private key and generated console password are stored in `.vm/<VM_NAME>/launcher-key` and `.vm/<VM_NAME>/recovery-password`. Use the latter as `vmadmin` for console recovery or administrative sudo. Keep them private. Automatic creation accepts only the built-in policy whose complete SHA256 matches the reviewed baseline. Review any change at the approval prompt.

For existing SSH guests, open the console with Show in VirtualBox Manager to verify the first fingerprint. The launcher installs a root-owned helper and constrained sudoers rules for Remote, the sandbox shell, credentials and review commands. It reads the owner-only recovery password over pinned SSH via standard input when needed. Manual installations without a recovery file prompt privately. The launcher uses an explicit SSH command so it bypasses interactive login profiles. It never automatically deletes an existing deployment. If SSH was disabled, use the manual console workflow below.

If startup fails, inspect `make vm-status`, then use `make vm-ssh` or the console. Exit the container shell to reach vmadmin. Check `sudo tail -n 80 /var/log/cloud-init-output.log` and `sudo sandbox status`. After correcting the problem, retry `make remote`. An interrupted or expired pairing can be repeated with `make remote-pair`.

If a previous first boot failed with `Service not ready: keycloak`, run `make remote` again from the host. Enter the guest sudo password to retry. The launcher checks the original policy digest, installs the current broker and retries first boot with core security checks. It no longer starts Keycloak. The launcher leaves the pending marker in place after any failure. A successful retry can still show the historical cloud-init error. Check `make remote-status` for current state.

### Upgrading an existing Remote guest

The first `make remote` with the project broker uses sudo to install the updated helper and rebuild the deployment. Finish active tasks before upgrading. The update preserves workspace, home, guest image locks and existing catalog approvals. It does not replace the original installer under /root/provision. Use a current trusted checkout for subsequent upgrades. Use `make approvals` and `make proxy-requests` for interactive review. See [project approvals](../README.md#run-project-dependencies-on-demand).

### Manual creation

Run `make vm-create` as your desktop user. Enter a unique console password privately. Review the pinned dependencies and any custom services and type `APPROVE` to authorize those exact images before boot. The installer verifies the Ubuntu cloud image signature and digest, creates a NAT guest with no shared folders and optional loopback SSH, attaches a NoCloud seed and opens the console. The seed includes a salted password hash and selected repository files. Protect the entire .vm directory, including backups. A new guest receives a snapshot of the current source, including uncommitted changes. Review it first.

Interactive vmadmin logins wait for cloud-init automatically. Inspect /var/log/cloud-init-output.log if installation fails. The installer copy is /root/provision. Retry with `sudo bash /root/provision/vm/bootstrap.sh`. Keep that copy under administrator control.

If an older installer reports `required variable DOCKER_SOCKET is missing` while running `servicectl list`, run these commands inside the guest after cloud-init finishes. The edit makes the readiness check use the same rootless Docker settings as startup. The retry keeps the original approval and reruns the security checks.

```bash
sudo sed -i 's/run("docker", "compose", "exec", "-T", "codex", "servicectl", "list")/run("make", "doctor")/' /root/provision/vm/first_boot.py
sudo bash /root/provision/vm/bootstrap.sh && sudo sandbox shell
```

Cloud-init can still show the original failure after a successful manual retry. Check the current stack with `sudo sandbox doctor`.

Use `make vm-status`, `make vm-stop` (ACPI shutdown), `make vm-start` (headless), and `make vm-console` (separate UI). After shutdown `make vm-destroy` requires the exact deletion confirmation. It deletes the VM, workspace and local state. Back up work first. Cancelling the password prompt or interrupting the download allows an immediate retry with `make vm-create`. Empty directories left by older versions are removed automatically. If a nonempty directory lacks a machine ID, inspect the files and VirtualBox registry before moving it aside. The destroy command preserves those files.

## SSH from the VirtualBox host

SSH is opt-in at creation. Install the OpenSSH client on the Linux host and add these lines to `vm/config.env` before running `make vm-create`. The file is sourced as trusted shell code and ignored by Git.

```sh
VM_SSH_PUBLIC_KEY="$HOME/.ssh/id_ed25519.pub"
VM_SSH_PORT=2222
```

Use a single OpenSSH Ed25519, RSA or NIST ECDSA public key without authorization options. The installer checks the public key, prints its fingerprint, removes the comment and includes only the public key in the private NoCloud seed. The matching private key stays on your host at the same path without the `.pub` suffix. Leave the setting empty to disable SSH for new VMs. Choose a free port between 1024 and 65535.

VirtualBox forwards TCP from 127.0.0.1 on the host to guest port 22. The firewall allows the VirtualBox NAT gateway source 10.0.2.2/32. The guest accepts public-key authentication and disables password login, root and sandbox SSH login, agent forwarding and port forwarding. Keep the console password for sudo and recovery.

1. In the guest console, exit the sandbox and run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` as vmadmin.
2. On the host run `make vm-ssh`. Compare the displayed fingerprint with the guest console before accepting it. The helper keeps a separate known_hosts file under the VM's private state directory.
3. Enter your sudo password when prompted to open the sandbox. Standard terminal copy and paste works without sharing the VirtualBox clipboard. Type `exit` to leave the container, then `exit` again to disconnect.

If the SSH port is busy, stop the conflicting listener before starting the VM. Changing vm/config.env after creation does not change the stored forwarding rule or guest keys. Do not ignore a changed host key warning. Verify the fingerprint through the console first. To create a separate VM while keeping an older one, choose another `VM_NAME` and a free port before creation, and ensure the host has sufficient RAM. For other hypervisors use the SSH source configuration below.

## Console keyboard and paste

New VirtualBox guests read the first layout in the host's /etc/default/keyboard during creation. Supported layouts are Austrian (`at`), German (`de`) and US English (`us`), with US fallback. Set `VM_KEYBOARD_LAYOUT=at` in vm/config.env to override detection before creation. Allow cloud-init to finish applying the layout. If AltGr+Q triggers Quit, select Right Ctrl as the Host Key Combination in VirtualBox Preferences under Input, Virtual Machine.

Existing guests retain their current layout. On a US console use Shift+2 for @. To change it permanently after logging in as vmadmin, run `sudo dpkg-reconfigure keyboard-configuration` and select German (Austria), then run `sudo setupcon -k`. Install console-setup first if needed.

For a running VM, place the guest cursor where you want the text. In a separate **host** terminal run `make vm-paste`, use Ctrl+Shift+V to paste one non-secret line, and press Enter. Check the typed text inside the guest before pressing Enter there. VirtualBox sends key events, so the guest receives no automatic Enter and shared clipboard stays off. Avoid passwords and tokens because the host echoes input and key events can be observed. The command supports up to 512 characters and rejects control characters and unsupported keys. Existing guests without a layout record default to US for paste. Override with `make vm-paste VM_PASTE_LAYOUT=at` if you switched the guest to Austrian.

## Proxmox or cloud guest

Start from a fresh Ubuntu Server 26.04 LTS amd64 guest with systemd, systemd-resolved stub DNS, public HTTPS and console access. Use a full VM with at least two CPUs, 8 GiB RAM and 16 GiB free disk space. Prefer the defaults above for integration tests. Make caps Codex at four CPUs or the number available to the guest, whichever is smaller. Keycloak can take several minutes on a two-CPU guest. Disable host shares, clipboard, USB and forwarded ports. Use the provider console. The default firewall blocks new SSH sessions. For key-only SSH administration, first configure sshd for keys only and put one trusted IPv4 source CIDR in /etc/codex-sandbox/ssh-source as root. The installer restricts SSH to public keys, denies root and sandbox logins over SSH and disables TCP and agent forwarding. Verify console recovery before changing firewall rules.

Copy a reviewed checkout to a directory controlled by the administrator. Install make, python3 and python3-yaml if absent. From that directory run `sudo make vm-bootstrap`. The installer rejects physical machines, other OS releases and existing Docker deployments on first install. The first manual bootstrap prompts for approval inside the guest.

## Cloud-init without VirtualBox

Run `make cloud-init` on your workstation. Provide a console password and approve the dependency digests. Attach the generated `.vm/cloud-init/user-data` and `.vm/cloud-init/meta-data` to a fresh Ubuntu Server cloud image using a [NoCloud datasource](https://docs.cloud-init.io/en/latest/reference/datasources/nocloud.html). The source snapshot is embedded, so private Git access is unnecessary. The rendered seed includes a password hash. Keep it private, and generate a new instance ID and seed for each guest. Move existing output aside before regenerating. Provider user-data size limits may require a local seed ISO.

Cloud-init runs the installer synchronously on first boot. It builds the local images, starts Codex, the broker and proxy and runs the core security checks. Application dependencies are fetched on demand. Allow several minutes. Systemd restores the verified stack after reboot. A failed security check stops the stack. Inspect the cloud-init log before retrying the trusted installer. Reinstalling a previously provisioned VM preserves its startup preferences.

## Additional services

Before creating a seed, add custom services in the ignored `config/services.local.yaml`. See [custom allowed images](../README.md#custom-allowed-images) for the schema, example and digest review. Local settings are copied into the private seed. For manual guest bootstrap use pinned digests for additions.

In the VM console, run `sudo sandbox images`, then `sudo sandbox image-add` and `sudo sandbox image-approve`. Edit with `sudo sandbox image-update NAME` or remove with `sudo sandbox image-remove NAME`, substituting the actual service name. Approve each batch to apply. Approval interrupts active Codex sessions. The broker ignores legacy autostart settings.

## Upgrading an existing VM

If the helper reports an unknown command, finish active work, stop the stack and copy a reviewed, updated checkout into an administrator-controlled directory in the guest. Run `sudo make vm-bootstrap` there and `sudo sandbox start` to rebuild the images. Existing approved digests for the four standard services migrate at startup. Review any older custom catalog before migration. Use the guest wizard for later changes. Host edits cannot update an already deployed seed. A stopped remote session needs `sudo sandbox remote-start` to resume.

## First use

On new VirtualBox guests, `/etc/profile.d/codex-sandbox.sh` runs `cloud-init status --wait --long && sudo sandbox shell` on interactive `vmadmin` logins. Enter your sudo password when prompted. Type `exit` to return to the VM. Use `touch ~/.skip-sandbox` there to skip automatic entry on subsequent logins. Run `sudo sandbox shell` to enter manually.

The `sandbox` helper runs commands as the unprivileged sandbox account. Exit the container shell to run these optional account commands in the guest.

```sh
sudo sandbox login
sudo sandbox remote-start
sudo sandbox remote-pair
```

For an older guest created before automatic startup, use the existing installation once from the administrator console. Review the candidate images before typing `APPROVE`. Skip approval if an approved catalog already exists.

```sh
sudo -iu sandbox
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
cd /opt/codex-sandbox
test -f config/approved.json || make approve-images
make start && make vm-security-test
```

The following Make commands run from `/opt/codex-sandbox` as the sandbox account. The VM user service restores a previously started deployment without rebuilding. Use `make stack-remote-stop` to return to local mode and `make stop` to disable restoration. Allow time for rootless Docker to finish starting after reboot, then check `make status` and, when enabled, `make stack-remote-status`. Restart failed restoration with `systemctl --user restart codex-sandbox`. Inspect `journalctl --user -u codex-sandbox`. Rootless Docker uses bounded logs. Review persistent workspace and image disk use separately.

## Boundaries and maintenance

The guest firewall drops unsolicited inbound connections, forwarded packets, external IPv6 and private IPv4 destinations except DHCP, resolver DNS and explicitly allowed SSH responses. Public web traffic and time synchronization remain available to the guest. The proxy controls sandbox HTTPS. Use hypervisor rules to block any public IPs that route back into your LAN. Verify isolation from your actual network, including a known listening LAN endpoint. Connection failures alone cannot prove filtering. Firewall rules are in /etc/codex-sandbox/firewall.nft. Inspect with `sudo nft list table inet codex_vm` from the administrator account.

Ubuntu unattended security updates are enabled. Schedule reboots and Docker package updates separately. Re-run the installer from a trusted copy to refresh deployed sources. It preserves local approvals, .env, login and workspace volumes. Stop before updating and rebuild with `make start`. Never run a privileged installer or sudo make from the sandbox-writable deployment directory. See [security guidance](../SECURITY.md) for credential risks.

## Manual VirtualBox setup

### 1. Create the VM on your Linux host

**Optional SSH access.** Before running `make vm-create`, add these settings to the Git-ignored `vm/config.env` on your host. Choose an existing OpenSSH public key.

```sh
VM_SSH_PUBLIC_KEY="$HOME/.ssh/id_ed25519.pub"
VM_SSH_PORT=2222
```

With this option, cloud-init authorizes the public key for `vmadmin`. VirtualBox forwards only `127.0.0.1:2222` to guest port 22. Leave the key setting empty for a console-only VM. Existing VMs keep their original settings.

From the repository directory, run the following command and follow the prompts to set a console password and approve the pinned test images.

```sh
make vm-create
```

### 2. Open the sandbox inside the VM

Log in as `vmadmin` with the console password you chose. On new VMs, interactive console and SSH logins automatically wait for cloud-init to finish building and testing the sandbox. This can take several minutes. Enter the same password at the sudo prompt to open the container shell.

Type `exit` to return to the VM administrator shell. There, run `touch ~/.skip-sandbox` to disable automatic entry or `rm -f ~/.skip-sandbox` to enable it again. A failed startup leaves you at the administrator prompt for troubleshooting.

For an existing VM, run the following command at the `vmadmin` prompt to enable automatic entry on future Bash logins. Run it only once.

```sh
echo 'if [[ $- == *i* && ! -e ~/.skip-sandbox ]]; then cloud-init status --wait --long && sudo sandbox shell; fi' >> ~/.profile
```

### Connect from the host over SSH (optional)

After provisioning, exit the container shell and verify the guest fingerprint in the VirtualBox console as `vmadmin` with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`. Then run this on the host and compare the fingerprint before accepting it.

```sh
make vm-ssh
```

Interactive SSH logins also open the sandbox automatically. Use the administrator password you set during creation for sudo. See [SSH setup and troubleshooting](#ssh-from-the-virtualbox-host).

### 3. Connect ChatGPT Remote (optional)

**Type `exit` to return to the VM's `vmadmin` prompt.** Run each command there, completing the sign-in prompts before starting remote mode.

```sh
sudo sandbox login
sudo sandbox remote-start
sudo sandbox remote-pair
```

Open Remote in the ChatGPT mobile app with the same account and follow the pairing prompts. Keep the pairing code private. Check the local process with `sudo sandbox remote-status`.

The VirtualBox setup is complete. For older VMs, host prerequisites, or other hypervisors, see the [Ubuntu Server 26.04 LTS installer](README.md). Use `make cloud-init` to generate private NoCloud seed files or `sudo make vm-bootstrap` from a trusted checkout inside a fresh guest.

## HTTPS credentials

Use the [host commands](../README.md#authenticate-to-an-https-site) after provisioning. They use the VM administrator SSH connection and sudo. Rules persist in VM volumes across restarts. Destroying the VM discards them.

### Startup recovery

Run `make vm-diagnose` on the host for a read-only summary of service states, the configured Bubblewrap profile and stale broker networks. Use `make remote` to install the update and recover an enabled VM. An intentionally stopped VM requires `sudo sandbox start` in the guest first.

Restore and launch share a lock. If Docker reports a missing Testcontainers or Compose network on the stopped sandbox broker, startup verifies the network ID and recreates only that broker with its existing decisions volume. Ordinary restoration uses local images. A failed repair stops that attempt and reports the cause. No global pruning is performed.

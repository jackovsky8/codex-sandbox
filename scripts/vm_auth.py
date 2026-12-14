"""Non-terminal SSH sudo for installation and recovery password rotation."""

import fcntl
import getpass
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import warnings


def read(path):
    if path.is_symlink():
        raise ValueError("Invalid recovery file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Expected an owner-only recovery file")
        data = f.read(4097).removesuffix(b"\n")
    if not data or len(data) > 4096 or b"\n" in data or b"\0" in data:
        raise ValueError("Invalid recovery file")
    return data + b"\n"


def authenticate(ssh, password, command):
    return subprocess.run([*ssh, "sudo -k -S -p '' " + command], input=password).returncode


def run(state, mode, ssh):
    path = state / "recovery-password"
    pending = state / "recovery-password.next"
    with os.fdopen(
        os.open(state / ".admin.lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "wb"
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if pending.exists():
            if authenticate(ssh, read(pending), "/usr/bin/true") == 0:
                pending.replace(path)
                if mode == "rotate":
                    print("Recovered interrupted password rotation.")
                    return
            elif mode != "rotate":
                raise ValueError("Run make vm-rotate-password to recover interrupted rotation")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = (
                read(path)
                if path.exists()
                else getpass.getpass("Current vmadmin password: ").encode() + b"\n"
            )
        if mode == "archive":
            payload = sys.stdin.buffer.read(2 * 1024 * 1024)
            if not payload.startswith(b"\xfd7zXZ\x00") or len(payload) >= 2 * 1024 * 1024:
                raise ValueError("Invalid installer")
            command = """sudo -k -S -p '' bash -ec 'umask 077; d=$(mktemp -d); trap "rm -rf -- $d" EXIT; cd "$d"; umask 022; echo ready; tar xJf -; bash "$d/vm/remote.sh" install'"""
            with subprocess.Popen(
                [*ssh, command], stdin=subprocess.PIPE, stdout=subprocess.PIPE
            ) as proc:
                proc.stdin.write(password)
                proc.stdin.flush()
                if proc.stdout.readline() != b"ready\n":
                    raise ValueError("Upgrade authentication failed")
                output, _ = proc.communicate(payload)
                sys.stdout.buffer.write(output)
                if proc.returncode:
                    sys.exit("Upgrade failed")
            return
        if mode == "install":
            if authenticate(ssh, password, sys.stdin.read()):
                sys.exit("Upgrade failed. Check the guest log and recovery password.")
            return
        if mode != "rotate":
            raise ValueError("Invalid operation")
        if not pending.exists():
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
            with os.fdopen(os.open(pending, flags, 0o600), "wb") as f:
                f.write(secrets.token_urlsafe(32).encode() + b"\n")
                f.flush()
                os.fsync(f.fileno())
        replacement = read(pending)
        # Wait for successful sudo before sending any input for chpasswd.
        with subprocess.Popen(
            [*ssh, "sudo -k -S -p '' /bin/sh -c 'echo ready; exec /usr/sbin/chpasswd'"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as proc:
            proc.stdin.write(password)
            proc.stdin.flush()
            if proc.stdout.readline() != b"ready\n":
                proc.stdin.close()
                raise ValueError("Authentication failed. Retry rotation with the current password.")
            proc.communicate(b"vmadmin:" + replacement)
            if proc.returncode:
                raise ValueError("Rotation interrupted. Retry make vm-rotate-password.")
        pending.replace(path)
        print("VM recovery password rotated.")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        run(Path(sys.argv[1]), sys.argv[2], sys.argv[3:])
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))

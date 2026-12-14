"""Relay only the browser protocol between two fixed guest commands."""

import fcntl
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def connect(state, port, broker):
    root = state / "browser"
    result = subprocess.run(
        ["bash", "vm/virtualbox/browser.sh", str(state)],
        stdout=subprocess.DEVNULL,
        timeout=1300,
        env={**os.environ, "VM_BROWSER_SSH_PORT": port},
    )
    if result.returncode:
        return
    ssh = [
        "ssh",
        "-T",
        "-F",
        "/dev/null",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={root}/known_hosts",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "ConnectTimeout=5",
        "-o",
        "LogLevel=ERROR",
        "-i",
        str(root / "key"),
        "-p",
        port,
        "relay@127.0.0.1",
    ]
    for _ in range(45):
        if broker.poll() is not None:
            return
        with subprocess.Popen(
            ssh, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        ) as worker:
            try:
                with selectors.DefaultSelector() as sel:
                    sel.register(worker.stdout, selectors.EVENT_READ, broker)
                    sel.register(broker.stdout, selectors.EVENT_READ, worker)
                    ready = False
                    while events := sel.select(310 if ready else 25):
                        for key, _ in events:
                            data = os.read(key.fd, 65536)
                            if not data:
                                if ready or key.data is worker:
                                    return
                                break
                            ready = True
                            while data:
                                data = data[os.write(key.data.stdin.fileno(), data) :]
                        else:
                            continue
                        break
                    if ready:
                        return
            finally:
                stop(worker)
        time.sleep(1)


def main():
    state = Path(sys.argv[1]).resolve()
    port = sys.argv[2]
    lock = (state / "browser-relay.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    args = [
        "ssh",
        "-T",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ServerAliveInterval=20",
        *sys.argv[3:],
        "sudo -n -H -u sandbox /usr/local/bin/codex-remote browser-relay",
    ]
    idle = time.monotonic() if (state / "browser/machine-id").exists() else None
    failures = 0
    while failures < 10:
        with subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        ) as broker:
            try:
                with selectors.DefaultSelector() as sel:
                    sel.register(broker.stdout, selectors.EVENT_READ)
                    while not sel.select(5):
                        if idle and time.monotonic() - idle > 120:
                            shutdown(state)
                            idle = None
                    if broker.stdout.readline(16) == b"START\n":
                        failures = 0
                        connect(state, port, broker)
                        idle = time.monotonic()
                    else:
                        failures += 1
            except (OSError, subprocess.TimeoutExpired):
                failures += 1
            finally:
                stop(broker)
        time.sleep(1)
    if idle:
        shutdown(state)


def shutdown(state):
    path = state / "browser/machine-id"
    if path.exists():
        id = path.read_text().strip()
        info = subprocess.run(
            ["VBoxManage", "showvminfo", id, "--machinereadable"], capture_output=True, text=True
        )
        expected = "pw-" + (state / "machine-id").read_text().strip()
        if f'name="{expected}"' in info.stdout.splitlines():
            subprocess.run(["VBoxManage", "controlvm", id, "acpipowerbutton"])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    main()

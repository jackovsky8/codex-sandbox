"""Select a persistent checkout and prepare Codex without trusting project configuration."""

import json
import os
import signal
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path("/workspace")
HOME = Path.home()
CONFIG = HOME / ".codex"
TEMPLATE = Path("/opt/sandbox-AGENTS.md")
BEGIN = "<!-- sandbox workspace begin -->"
END = "<!-- sandbox workspace end -->"


def checkouts():
    result = {}
    for folder in ROOT.iterdir():
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", folder.name):
            continue
        if folder.is_symlink() or not folder.is_dir() or (folder / ".git").is_symlink():
            continue
        if not ((folder / ".git").is_dir() or (folder / ".git").is_file()):
            continue
        proc = subprocess.run(
            ["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
            env={
                "PATH": "/usr/bin:/bin",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
            },
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout.strip() == str(folder):
            result[folder.name] = folder
    return result


def read(path):
    if path.is_symlink():
        raise ValueError(f"Refusing symlink at {path}")
    return path.read_text() if path.exists() else ""


def save(path, text):
    if read(path) == text:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        out.write(text)
    os.replace(out.name, path)


def selected(projects):
    name = read(CONFIG / "sandbox-project").strip()
    if name:
        return projects.get(name, ROOT)
    return next(iter(projects.values())) if len(projects) == 1 else ROOT


CACHE_DIRS = (".m2/repository", ".npm", ".cache/ms-playwright", ".cache/playwright-runtime")


def cache_roots(home):
    roots = ["/workspace"]
    for directory in CACHE_DIRS:
        parent = home
        for part in Path(directory).parts:
            parent /= part
            if parent.is_symlink():
                raise ValueError("Cache path is a symlink")
            parent.mkdir(mode=0o700, exist_ok=True)
        roots.append(str(parent))
    return roots


def configure():
    path = CONFIG / "config.toml"
    raw = read(path)
    config = tomllib.loads(raw)
    if not raw:
        raw = Path("/opt/sandbox-config.toml").read_text()
        config = tomllib.loads(raw)
    settings = config.get("sandbox_workspace_write", {})
    if "/workspace" not in settings.get("writable_roots", []):
        header = "[sandbox_workspace_write]"
        if "writable_roots" in settings or (
            "sandbox_workspace_write" in config and header not in raw.splitlines()
        ):
            print(
                "Custom writable roots preserved. Include /workspace in sandbox_workspace_write.writable_roots.",
                file=sys.stderr,
            )
            return
        if "sandbox_workspace_write" not in config:
            raw += "\n" + header + "\n"
        raw = re.sub(
            r"(?m)^\[sandbox_workspace_write\]$",
            header + '\nwritable_roots = ["/workspace"]',
            raw,
            count=1,
        )
        settings["writable_roots"] = ["/workspace"]
        config["sandbox_workspace_write"] = settings
        if tomllib.loads(raw) != config:
            raise ValueError("Cannot safely migrate custom TOML")
    roots = cache_roots(CONFIG.parent)
    if settings.get("writable_roots") == ["/workspace"]:
        updated = re.sub(
            r'(?m)^writable_roots\s*=\s*\["/workspace"\]$',
            "writable_roots = " + json.dumps(roots),
            raw,
            count=1,
        )
        settings["writable_roots"] = roots
        if tomllib.loads(updated) == config:
            raw = updated
    save(path, raw)


def instructions(folder):
    path = CONFIG / "AGENTS.md"
    current = read(path)
    if BEGIN in current or END in current:
        if (
            current.count(BEGIN) != 1
            or current.count(END) != 1
            or current.index(BEGIN) > current.index(END)
        ):
            raise ValueError("Conflicting managed instructions")
        before, after = current.split(BEGIN)[0], current.split(END)[1]
    else:
        before, after = current + ("\n\n" if current else ""), "\n"
    guidance = f"The workspace root is {ROOT}. Read {ROOT}/AGENTS.md before project work.\n"
    if folder != ROOT:
        guidance += (
            f"The selected Git checkout is {folder}. For a new session in ~/Documents/Codex, "
            f"use {folder} as the working directory for project commands. Read {folder}/AGENTS.md "
            f"if present and discover project skills under {folder}/.agents/skills. "
            "Respect an explicit choice of another project. Never move or delete an existing session.\n"
        )
    else:
        guidance += "No checkout selected. Ask which project to use before editing project files.\n"
    save(
        path,
        before + BEGIN + "\n" + guidance + "\n" + TEMPLATE.read_text().strip() + "\n" + END + after,
    )


def server_cwd():
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = path.read_bytes().split(b"\0")
            if args[1:2] == [b"app-server"] and b"--remote-control" in args:
                return (path.parent / "cwd").readlink()
        except OSError:
            continue
    return None


def status(folder):
    actual = server_cwd()
    print("Selected directory", folder)
    print("Remote app-server directory", actual or "not running")
    cfg = tomllib.loads(read(CONFIG / "config.toml"))
    print("Sandbox mode", cfg.get("sandbox_mode", "unspecified"))
    print(
        "Additional writable roots",
        cfg.get("sandbox_workspace_write", {}).get("writable_roots", []),
    )
    for base in dict.fromkeys([CONFIG, ROOT, folder]):
        path = base / "AGENTS.md"
        print(path, "present" if path.is_file() else "missing")
    try:
        shell_probe(folder)
    except (SystemExit, OSError, ValueError, KeyError) as error:
        reason = str(error) if isinstance(error, SystemExit) else "sandbox probe failed"
        print(f"Codex shell degraded ({reason}). Remote can connect. See README for diagnostics.")


def shell_probe(folder, browser=False):
    """Test Remote's thread policy without attaching to the live server or sending a prompt."""
    cfg = tomllib.loads(read(CONFIG / "config.toml"))
    if cfg.get("sandbox_mode") != "workspace-write":
        sys.exit("Expected workspace-write mode")
    settings = cfg.get("sandbox_workspace_write", {})
    if "/workspace" not in settings.get("writable_roots", []):
        sys.exit("Missing /workspace writable root")
    command = r"""
        test "$(id -u)" = 1000
        test ! -S /var/run/docker.sock
        test -r /workspace/AGENTS.md
        test -r "$HOME/.codex/AGENTS.md"
        grep -Eq '^CapEff:[[:space:]]+0+$' /proc/self/status
        grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status
        grep -Eq '^Seccomp:[[:space:]]+2$' /proc/self/status
        test ! -w "$HOME/.codex/config.toml"
        file=$(mktemp /workspace/.bwrap-test.XXXXXXXX)
        rm "$file"
        pwd
    """
    if browser:
        command += "\nsandbox-e2e doctor\n"
    with tempfile.TemporaryDirectory(dir=HOME) as temp:
        # Keep the second server's state separate and copy no credentials, hooks or plugins.
        (Path(temp) / "config.toml").write_text(
            'sandbox_mode = "workspace-write"\napproval_policy = "never"\n'
            "[sandbox_workspace_write]\nwritable_roots = "
            + json.dumps(settings["writable_roots"])
            + "\n"
            + "network_access = "
            + json.dumps(settings.get("network_access", False))
            + "\n"
        )
        proc = subprocess.Popen(
            ["codex", "app-server", "--listen", "stdio://"],
            env={**os.environ, "CODEX_HOME": temp},
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )

        def rpc(number, method, params):
            msg = {"method": method, "params": params}
            if number:
                msg["id"] = number
            print(json.dumps(msg), file=proc.stdin, flush=True)
            if number:
                for line in proc.stdout:
                    reply = json.loads(line)
                    if reply.get("id") == number and "result" in reply:
                        return reply["result"]
                    if reply.get("id") == number:
                        break
                sys.exit("App-server probe failed at " + method)

        def timeout(*_):
            sys.exit("Shell probe timed out")

        signal.signal(signal.SIGALRM, timeout)
        signal.alarm(180 if browser else 40)
        try:
            rpc(1, "initialize", {"clientInfo": {"name": "workspace-check", "version": "1.0"}})
            rpc(None, "initialized", {})
            thread = rpc(2, "thread/start", {"ephemeral": True})
            policy = thread["sandbox"]
            # Codex omits the implicit cwd from additional writable roots.
            if policy.get("type") != "workspaceWrite" or (
                folder != ROOT and str(ROOT) not in policy.get("writableRoots", [])
            ):
                sys.exit("Unexpected app-server sandbox policy")
            result = rpc(
                3,
                "command/exec",
                {
                    "command": ["sh", "-ec", command],
                    "cwd": str(folder),
                    "sandboxPolicy": policy,
                    "timeoutMs": 165000 if browser else 15000,
                },
            )
            if browser:
                for line in result["stdout"].splitlines():
                    if re.fullmatch(r"(PASS|FAIL|BLOCKED) [a-zA-Z0-9 ._-]{1,100}", line):
                        print(line)
            if result["exitCode"] or (not browser and result["stdout"].strip() != str(folder)):
                error = result["stderr"]
                if "bwrap:" in error:
                    sys.exit("Bubblewrap denied namespace or mount setup")
                if browser:
                    sys.exit("Browser diagnostics incomplete. Review failed or blocked checks.")
                sys.exit("Workspace read, write or isolation check failed")
        finally:
            signal.alarm(0)
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    print("Codex shell ready")


def main(args):
    if CONFIG.is_symlink():
        raise ValueError("Refusing symlinked Codex home")
    CONFIG.mkdir(exist_ok=True, mode=0o700)
    projects = checkouts()
    if args == ["list"]:
        print("\n".join(sorted(projects)) or "No Git checkouts found")
        return
    if args == ["select"]:
        name = sys.stdin.readline(256).rstrip("\n")
        if name not in projects:
            sys.exit("Choose a checkout from make workspace-list")
        save(CONFIG / "sandbox-project", name + "\n")
        print("Selected", projects[name])
        return
    folder = selected(projects)
    if args == ["browser-check"]:
        return shell_probe(folder, True)
    if args == ["probe"]:
        return shell_probe(folder)
    if args == ["status"]:
        return status(folder)
    if args == ["changed"]:
        sys.exit(0 if server_cwd() not in (None, folder) else 1)
    if args[:1] != ["launch"] or len(args) < 2:
        sys.exit("Expected a launch command")
    configure()
    instructions(folder)
    os.chdir(folder)
    os.environ["PWD"] = str(folder)
    os.execvp(args[1], args[1:])


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError) as error:
        sys.exit(
            f"Workspace setup failed ({type(error).__name__}). Check managed files in ~/.codex."
        )

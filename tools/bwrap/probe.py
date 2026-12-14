"""Run only inside a disposable, offline Codex image. No server login is needed."""

import json
import os
from pathlib import Path
import subprocess
import sys

home = Path.home()
scratch = home / "Documents/Codex/test"
repo = Path("/workspace/demo")
config = home / ".codex"
if os.environ.get("BWRAP_DISPOSABLE") != "1" or (config / "AGENTS.md").exists():
    sys.exit("Use the disposable container from check.sh")
config.mkdir(parents=True, exist_ok=True)
for folder in (scratch, repo):
    folder.mkdir(parents=True, exist_ok=False)
(config / "config.toml").write_text(
    'sandbox_mode = "workspace-write"\napproval_policy = "never"\n'
    '[sandbox_workspace_write]\nnetwork_access = true\nwritable_roots = ["/workspace"]\n'
)
subprocess.run(["git", "init", "-q", str(repo)], check=True)
(repo / ".agents/skills/example").mkdir(parents=True)
(repo / ".agents/skills/example/SKILL.md").write_text(
    "---\nname: example\ndescription: Check fixture access.\n---\nexample\n"
)
(repo / "AGENTS.md").write_text("repository\n")
(repo.parent / "AGENTS.md").write_text("workspace\n")
(config / "AGENTS.md").write_text("global\n")
command = r"""
pwd
grep -qx global "$HOME/.codex/AGENTS.md"
grep -qx workspace /workspace/AGENTS.md
grep -qx repository /workspace/demo/AGENTS.md
grep -qx example /workspace/demo/.agents/skills/example/SKILL.md
test "$(git -C /workspace/demo rev-parse --show-toplevel)" = /workspace/demo
test "$(id -u)" = 1000
test ! -S /var/run/docker.sock
touch /workspace/demo/work
rm /workspace/demo/work
for path in "$HOME/outside" "$HOME/.codex/outside" /workspace/demo/.git/probe /workspace/demo/.agents/probe; do
    if touch "$path" 2>/dev/null; then echo "Unexpected write $path"; exit 1; fi
done
grep -Eq '^CapEff:[[:space:]]+0+$' /proc/self/status
grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status
grep -Eq '^Seccomp:[[:space:]]+2$' /proc/self/status
grep -E 'CapEff|NoNewPrivs|Seccomp' /proc/self/status
if unshare -U true 2>/dev/null; then echo 'Additional user namespace available'; else echo 'Additional user namespace denied'; fi
"""
server = subprocess.Popen(
    ["codex", "app-server", "--listen", "stdio://"],
    cwd=repo,
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    text=True,
    env={**os.environ, "CODEX_HOME": str(config)},
)


def rpc(number, method, params):
    item = {"method": method, "params": params}
    if number:
        item["id"] = number
    print(json.dumps(item), file=server.stdin, flush=True)
    if not number:
        return
    for line in server.stdout:
        reply = json.loads(line)
        if reply.get("id") == number:
            if "error" in reply:
                raise RuntimeError(method + " failed")
            return reply["result"]
    raise RuntimeError("App-server disconnected")


try:
    rpc(1, "initialize", {"clientInfo": {"name": "sandbox-check", "version": "1.0"}})
    rpc(None, "initialized", {})
    skills = rpc(9, "skills/list", {"cwds": [str(repo)]})
    if not any(skill["name"] == "example" for row in skills["data"] for skill in row["skills"]):
        raise RuntimeError("Repository skill undiscovered")
    print("Repository skill discovered")
    for number, folder in enumerate((repo, scratch), 2):
        options = {} if folder == repo else {"cwd": str(folder)}
        thread = rpc(number, "thread/start", {"ephemeral": True, **options})
        policy = thread["sandbox"]
        if (
            thread["cwd"] != str(folder)
            or policy["type"] != "workspaceWrite"
            or "/workspace" not in policy["writableRoots"]
        ):
            raise RuntimeError("Unexpected workspace settings")
        result = rpc(
            number + 10,
            "command/exec",
            {"command": ["sh", "-ec", command], "cwd": thread["cwd"], "sandboxPolicy": policy},
        )
        print(result["stdout"], end="")
        if result["exitCode"] != 0 or result["stdout"].splitlines()[0] != str(folder):
            raise RuntimeError(result["stderr"][:300] or "Workspace verification failed")
finally:
    server.terminate()
    server.wait(timeout=10)

"""Format one isolated snapshot. Only the JSON result goes to stdout."""

import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib


def run(*args):
    subprocess.run(args, check=True, stdout=sys.stderr)


def normalize(text, kind):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if kind == "text":
        text = "\n".join(line.rstrip(" \t") for line in text.split("\n"))
    return text.rstrip("\n") + "\n"


def main():
    files = json.load(sys.stdin)
    groups = {}
    for name, (kind, text) in files.items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(normalize(text, kind))
        groups.setdefault(kind, []).append("./" + name)
    py = groups.get("python", [])
    if sys.argv[1] == "lint":
        if py:
            run("ruff", "check", "--no-cache", "--config", "ruff.toml", *py)
        for name in groups.get("shell", []):
            run("bash", "-n", name)
        return
    if py:
        run("ruff", "format", "--no-cache", "--config", "ruff.toml", *py)
    for name in groups.get("shell", []):
        run("shfmt", "-ln", "bash", "-i", "4", "-w", name)
    for name in groups.get("docker", []):
        run("dockerfmt", "-w", name)
    for name in groups.get("toml", []):
        run("taplo", "format", "--config", ".taplo.toml", name)
    if "prettier" in groups:
        run(
            "prettier",
            "--write",
            "--config",
            ".prettierrc.json",
            "--plugin",
            "@prettier/plugin-xml",
            *groups["prettier"],
        )
    output = {}
    for name, (kind, before) in files.items():
        after = normalize(Path(name).read_text(), kind)
        if kind == "python" and ast.dump(ast.parse(before)) != ast.dump(ast.parse(after)):
            raise ValueError("Python syntax tree changed: " + name)
        if kind == "toml" and tomllib.loads(before) != tomllib.loads(after):
            raise ValueError("TOML values changed: " + name)
        output[name] = after
    json.dump(output, sys.stdout)


with tempfile.TemporaryDirectory() as work:
    os.chdir(work)
    main()

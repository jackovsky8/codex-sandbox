"""Build immutable approval snapshots from public defaults and local additions."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from broker.policy import parse, repository, snapshot, validate

CONFIG = ROOT / "config"
LOCAL = CONFIG / "services.local.yaml"
APPROVED = CONFIG / "approved.json"
PENDING = CONFIG / "candidates.json"


class Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("Duplicate YAML keys are not allowed")
        return result


def read_yaml(path):
    if path.is_symlink():
        raise ValueError(f"Unexpected symlink: {path}")
    try:
        data = yaml.load(path.read_text(), Loader=Loader)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in {path}") from exc
    if (
        not isinstance(data, dict)
        or set(data) != {"services"}
        or not isinstance(data["services"], dict)
    ):
        raise ValueError(f"{path}: expected a services mapping")
    return data["services"]


def defaults():
    return validate(read_yaml(CONFIG / "services.yaml"))


def desired():
    base = defaults()
    extra = read_yaml(LOCAL) if LOCAL.exists() else {}
    if base.keys() & extra.keys():
        raise ValueError("Local services cannot replace built-in names")
    return validate(base | extra)


def encode(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(
            yaml.safe_dump(data, sort_keys=False).encode()
            if path.suffix == ".yaml"
            else encode(data)
        )
    os.replace(out.name, path)


def load_snapshot(path):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"Invalid approval file: {path}")
    if "services" not in data:
        # Legacy deployments stored only digests for the built-in services.
        return snapshot(defaults(), data)
    return parse(data)


def active():
    return load_snapshot(APPROVED)


def resolve(tag):
    if "@" in tag:
        return tag
    output = subprocess.check_output(["docker", "buildx", "imagetools", "inspect", tag], text=True)
    for line in output.splitlines():
        if line.startswith("Digest:"):
            return repository(tag) + "@" + line.split()[1]
    raise ValueError(f"Could not resolve {tag}")


def candidate(services, previous=None, refresh=()):
    validate(services)
    previous = previous or {"images": {}, "services": {}}
    images = {}
    for name, spec in services.items():
        if name not in refresh and previous["services"].get(name, {}).get("image") == spec["image"]:
            images[name] = previous["images"][name]
        else:
            images[name] = resolve(spec["image"])
    return snapshot(services, images)


def review(data):
    services = data["services"]
    lines = ["", "Service dependencies"]
    for index, (name, spec) in enumerate(services.items(), 1):
        repo, digest = data["images"][name].split("@sha256:")
        startup = "on demand"
        lines.extend(
            [
                "",
                f"[{index}/{len(services)}] {name}",
                f"  Image       {spec['image']}",
                f"  Repository  {repo}",
                f"  SHA256      {digest}",
                f"  Port        {spec['port']} TCP",
                f"  Memory      {spec['memory']}",
                f"  UID:GID     {spec.get('user', '1000:1000')}",
                f"  Startup     {startup}",
            ]
        )
        if "command" in spec:
            lines.append(f"  Command     {json.dumps(spec['command'])}")
        if spec.get("environment"):
            lines.append("  Env names   " + ", ".join(spec["environment"]))
    lines.extend(["", "Policy SHA256", "  " + hashlib.sha256(encode(data)).hexdigest(), ""])
    print("\n".join(lines), file=sys.stderr)

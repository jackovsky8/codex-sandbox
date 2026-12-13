"""Shared validation for administrator tools and the socket-owning broker."""

import re

NAME = r"[a-z][a-z0-9-]{0,30}[a-z0-9]|[a-z]"
RESERVED = {"localhost", "proxy", "broker", "codex", "unknown", "create", "host", "gateway"}
DIGEST = r"sha256:[0-9a-f]{64}"
REPO = r"(?:[a-z0-9][a-z0-9.-]*(?::[0-9]+)?/)*(?:[a-z0-9][a-z0-9_.-]*)"
FIELDS = {"image", "port", "memory", "user", "command", "environment", "autostart"}


def repository(ref):
    if not isinstance(ref, str) or not re.fullmatch(
        rf"{REPO}(?::[A-Za-z0-9_][A-Za-z0-9_.-]{{0,127}}|@{DIGEST})", ref
    ):
        raise ValueError("Use repository:tag or repository@sha256:<64 lowercase hex characters>")
    repo = ref.split("@")[0] if "@" in ref else ref.rsplit(":", 1)[0]
    return repo.removeprefix("docker.io/").removeprefix("library/")


def validate(services):
    if not isinstance(services, dict) or not services:
        raise ValueError("Expected a nonempty services mapping")
    for name, spec in services.items():
        if (
            not isinstance(name, str)
            or not re.fullmatch(NAME, name)
            or name in RESERVED
            or name.startswith("codex-sandbox-")
        ):
            raise ValueError(f"Invalid or reserved service name: {name}")
        if not isinstance(spec, dict) or spec.keys() - FIELDS:
            raise ValueError(f"{name}: unsupported service fields")
        repository(spec.get("image"))
        port = spec.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError(f"{name}: invalid TCP port")
        memory = spec.get("memory")
        if (
            not isinstance(memory, str)
            or not re.fullmatch(r"[1-9][0-9]{1,3}m", memory)
            or not 32 <= int(memory[:-1]) <= 4096
        ):
            raise ValueError(f"{name}: memory must be 32m to 4096m")
        user = spec.get("user", "1000:1000")
        if (
            not isinstance(user, str)
            or not re.fullmatch(r"[1-9][0-9]{0,4}:[0-9]{1,5}", user)
            or max(map(int, user.split(":"))) > 65535
        ):
            raise ValueError(f"{name}: expected non-root numeric UID:GID")
        if type(spec.get("autostart", False)) is not bool:
            raise ValueError(f"{name}: autostart must be boolean")
        env = spec.get("environment", {})
        if not isinstance(env, dict) or any(
            not isinstance(k, str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k)
            or not isinstance(v, str)
            or "\0" in v
            for k, v in env.items()
        ):
            raise ValueError(f"{name}: environment must map variable names to strings")
        if "command" in spec:
            args = spec["command"]
            if (
                not isinstance(args, list)
                or not args
                or any(not isinstance(a, str) or "\0" in a for a in args)
            ):
                raise ValueError(f"{name}: command must be a nonempty string array")
    return services


def snapshot(services, images):
    validate(services)
    if not isinstance(images, dict) or images.keys() != services.keys():
        raise ValueError("Image lock differs from the service catalog")
    for name, ref in images.items():
        requested = services[name]["image"]
        if (
            not isinstance(ref, str)
            or "@" not in ref
            or repository(ref) != repository(requested)
            or ("@" in requested and requested.split("@")[1] != ref.split("@")[1])
        ):
            raise ValueError(f"{name}: wrong repository or digest")
    return {"services": services, "images": images}


def parse(data):
    if not isinstance(data, dict) or set(data) != {"services", "images"}:
        raise ValueError("Expected approved service and image mappings")
    return snapshot(data["services"], data["images"])

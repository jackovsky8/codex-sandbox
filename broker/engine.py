"""Reconstruct constrained projects. Raw Docker options never pass through."""

import base64
import io
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import PurePosixPath

if __package__:
    from . import fixtures
    from .approvals import require, digest, reference, canonical
else:
    import fixtures
    from approvals import require, digest, reference, canonical

LABEL = "local.sandbox.request"
SCOPE = "local.sandbox.scope"
CREATED = "local.sandbox.created"
SAFE_NAME = r"[a-z0-9][a-z0-9_-]{0,62}"
LIMITS = {
    "cpus": "1.0",
    "mem_limit": "1024m",
    "pids_limit": 256,
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges:true"],
    "restart": "no",
    "logging": {"driver": "local", "options": {"max-size": "5m", "max-file": "2"}},
}


def fields(obj, keys):
    require(isinstance(obj, dict), "Expected a mapping")
    extra = set(obj) - set(keys.split())
    require(not extra, "Forbidden or unsupported fields: " + ", ".join(sorted(extra)))


def name(value):
    require(
        isinstance(value, str) and re.fullmatch(SAFE_NAME, value), "Invalid project or service name"
    )
    return value


def args(values):
    require(
        values is None
        or isinstance(values, list)
        and all(isinstance(s, str) and "\0" not in s for s in values),
        "Commands must be argument arrays",
    )
    return values


def environment(env):
    require(
        isinstance(env, dict)
        and all(
            re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*", k) and isinstance(v, str) and "\0" not in v
            for k, v in env.items()
        ),
        "Invalid environment",
    )
    return env


def port(n):
    require(type(n) == int and 0 < n < 65536, "Invalid TCP port")
    return n


def files(snapshot, fixture=False, build=False):
    fields(snapshot, "files directory")
    entries = snapshot["files"]
    require(
        isinstance(entries, dict)
        and 0 < len(entries) <= (5000 if fixture else 2048)
        and type(snapshot["directory"]) == bool
    )
    total = 0
    limit = fixtures.BUILD if build else fixtures.TOTAL if fixture else 5 * 1024**2
    for path, raw in entries.items():
        p = PurePosixPath(path)
        require(
            not p.is_absolute()
            and str(p) == path
            and p.name
            and not set(p.parts) & {"..", ".git", ".ssh", ".aws", ".codex"}
            and all(
                re.fullmatch(r"[a-zA-Z0-9_.@+-]+", x) and not x.startswith(".env") for x in p.parts
            ),
            "Unsafe snapshot path",
        )
        if isinstance(raw, dict):
            require((fixture or build) and fixtures.safe(path), "Unsafe snapshot")
            require(
                type(raw.get("size")) == int and 0 <= raw["size"] <= limit - total,
                "Snapshot too large",
            )
            total += raw["size"]
            # Scan a marker even if the opening or closing text crosses a chunk boundary.
            tail = b""
            for part in fixtures.verified_chunks(raw, fixtures.BUILD if build else fixtures.FILE):
                block = tail + part
                require(
                    not re.search(rb"-----BEGIN [^\n]*PRIVATE KEY-----", block),
                    "Private key refused",
                )
                line = block.rsplit(b"\n", 1)[-1]
                tail = (b"-----BEGIN " if b"-----BEGIN " in line else b"") + line[-16:]
        else:
            require(fixtures.safe(path) or (not fixture and path == ".dockerignore"), "Unsafe file")
            content = base64.b64decode(raw, validate=True)
            require(
                not re.search(rb"-----BEGIN [^\n]*PRIVATE KEY-----", content), "Private key refused"
            )
            total += len(content)
            require(total <= limit, "Snapshot too large")
    require(snapshot["directory"] or len(entries) == 1)
    return entries


def instructions(build):
    fields(build, "snapshot dockerfile network")
    require(build.get("network", "default") in ("default", "none"))
    path = build.get("dockerfile", "Dockerfile")
    data = files(build["snapshot"], build=True)
    require(build["snapshot"]["directory"] and path in data, "Missing Dockerfile")
    require(isinstance(data[path], str), "Dockerfile must be inline")
    source = base64.b64decode(data[path], validate=True)
    require(len(source) <= 5 * 1024**2, "Dockerfile exceeds 5 MiB")
    lines = source.decode().splitlines()
    out = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        require(
            not line.endswith("\\")
            and re.fullmatch(r"(FROM|RUN|COPY|WORKDIR|USER|EXPOSE|ENTRYPOINT|CMD|ENV) .+", line)
            and not line.split(" ", 1)[1].lstrip().startswith("--")
            and "<<" not in line,
            "Unsupported build instruction",
        )
        out.append(line)
    require(
        out and out[0].startswith("FROM ") and sum(x.startswith("FROM ") for x in out) == 1,
        "Only single-stage offline builds are allowed",
    )
    return reference(out[0][5:]), out


def service(spec, volumes, networks):
    fields(
        spec,
        "image command entrypoint environment user ports expose volumes healthcheck restart networks depends_on build profiles container_name",
    )
    require(("build" in spec) != ("image" in spec), "Use either a build snapshot or an image")
    result = {**LIMITS, "user": spec.get("user", "1000:1000")}
    require(
        re.fullmatch(r"[1-9][0-9]{0,4}:[0-9]{1,5}", result["user"])
        and max(map(int, result["user"].split(":"))) <= 65535,
        "Specify a non-root UID:GID",
    )
    if "build" in spec:
        base, lines = instructions(spec["build"])
        result["build"] = {"snapshot": spec["build"]["snapshot"], "steps": lines, "base": base}
        if spec["build"].get("dockerfile", "Dockerfile") != "Dockerfile":
            result["build"]["dockerfile"] = spec["build"]["dockerfile"]
    else:
        result["image"] = reference(spec["image"])
    for key in ("command", "entrypoint"):
        if spec.get(key) is not None:
            result[key] = args(spec[key])
    result["environment"] = environment(spec.get("environment", {}))
    if "healthcheck" in spec:
        health = spec["healthcheck"]
        fields(health, "test interval timeout retries start_period start_interval")
        require(args(health["test"]) and health["test"][0] in ("CMD", "CMD-SHELL"))
        for k, v in health.items():
            if k != "test":
                require(
                    type(v) == int and 1 <= v <= 300
                    if k == "retries"
                    else re.fullmatch(r"[0-9]+(ms|s|m|h)", v)
                )
        result["healthcheck"] = health
    deps = spec.get("depends_on", {})
    for k, v in deps.items():
        name(k)
        fields(v, "condition required restart")
        require(
            v["condition"]
            in ("service_started", "service_healthy", "service_completed_successfully")
        )
        require(all(type(v[field]) == bool for field in v if field != "condition"))
    result["depends_on"] = deps
    for network, options in spec.get("networks", {}).items():
        require(network in networks and not options, "Only isolated project networks are available")
    mappings = []
    for mapping in spec.get("ports", []):
        fields(mapping, "target protocol host_ip published mode")
        require(
            mapping.get("host_ip", "127.0.0.1") in ("", "127.0.0.1")
            and mapping.get("protocol", "tcp") == "tcp",
            "Only sandbox-local TCP mappings are available",
        )
        mappings.append(port(mapping["target"]))
    for exposed in spec.get("expose", []):
        mappings.append(port(int(str(exposed).removesuffix("/tcp"))))
    require(len(set(mappings)) <= 8, "At most eight TCP mappings per service")
    result["mapped"] = sorted(set(mappings))
    mounts = []
    for mount in spec.get("volumes", []):
        fields(mount, "type source target read_only bind volume snapshot")
        target = mount["target"]
        require(
            re.fullmatch(r"/[a-zA-Z0-9_./-]+", target)
            and ".." not in target
            and not target.endswith(".sock"),
            "Invalid mount destination",
        )
        require(not mount.get("volume") and not set(mount.get("bind", {})) - {"create_host_path"})
        if mount["type"] == "volume":
            source = name(mount["source"])
            require(source in volumes, "Undeclared volume")
            mounts.append(
                {"source": source, "target": target, "read_only": mount.get("read_only") is True}
            )
        else:
            require(
                mount["type"] == "bind"
                and mount.get("read_only") is True
                and "source" not in mount,
                "Host mounts forbidden",
            )
            files(mount["snapshot"], fixture=True)
            mounts.append({"snapshot": mount["snapshot"], "target": target, "read_only": True})
    result["volumes"] = mounts
    return result


def project(model):
    fields(model, "name services networks volumes")
    scope = name(model["name"])
    volumes = model.get("volumes", {})
    networks = model.get("networks", {})
    require(len(networks) <= 1, "Use one isolated network per project")
    for objects in (networks, volumes):
        for k, v in objects.items():
            name(k)
            fields(v or {}, "name internal ipam" if objects is networks else "name")
            require(not (v or {}).get("ipam"), "Custom routing is forbidden")
    require(0 < len(model["services"]) <= 12 and len(volumes) <= 24, "Project quota exceeded")
    services = {}
    for k, v in model["services"].items():
        name(k)
        try:
            services[k] = service(v, volumes, networks)
        except ValueError as exc:
            raise ValueError(f"Service {k}: {exc}") from None
    require(all(set(s["depends_on"]) <= services.keys() for s in services.values()))
    refs = sorted({s["image"] if "image" in s else s["build"]["base"] for s in services.values()})
    return {"scope": "compose-" + scope, "services": services, "images": refs}


def archive(entries, data=None):
    if data is None:
        data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for path, encoded in entries.items():
            info = tarfile.TarInfo(path)
            info.mode = 0o444
            if isinstance(encoded, dict):
                # Verify again immediately before the daemon gets the immutable archive.
                info.size = encoded["size"]
                with tempfile.SpooledTemporaryFile(
                    max_size=fixtures.CHUNK, dir=fixtures.store.ROOT
                ) as source:
                    for part in fixtures.verified_chunks(encoded, fixtures.BUILD):
                        source.write(part)
                    source.seek(0)
                    tar.addfile(info, source)
            else:
                raw = base64.b64decode(encoded, validate=True)
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
    data.seek(0)
    return data


def ensure(client, ref):
    import docker

    try:
        return client.images.get(ref)
    except docker.errors.ImageNotFound:
        client.api.pull(ref)
        return client.images.get(ref)


def build_image(client, build, pins):
    base = pins[build["base"]]
    image = ensure(client, base)
    require(not image.attrs["Config"].get("OnBuild"), "ONBUILD is disabled")
    data = dict(build["snapshot"]["files"])
    dockerfile = "\n".join(["FROM " + base, *build["steps"][1:]]) + "\n"
    data["Dockerfile"] = base64.b64encode(dockerfile.encode()).decode()
    data.pop(".dockerignore", None)
    tag = "sandbox-build:" + digest([build, base])
    with tempfile.TemporaryFile(dir=fixtures.store.ROOT) as context:
        image, _ = client.images.build(
            fileobj=archive(data, context),
            custom_context=True,
            network_mode="none",
            pull=False,
            use_config_proxy=False,
            rm=True,
            forcerm=True,
            tag=tag,
            container_limits={"memory": 1073741824, "cpushares": 512},
        )
    return image.id


def managed_network(client, scope):
    import docker

    netname = "sb-" + scope
    try:
        net = client.networks.get(netname)
    except docker.errors.NotFound:
        net = client.networks.create(
            netname,
            internal=True,
            labels={SCOPE: scope},
            options={"com.docker.network.bridge.gateway_mode_ipv4": "isolated"},
        )
        net.reload()
    require(
        net.attrs.get("Labels", {}).get(SCOPE) == scope
        and net.attrs.get("Internal")
        and net.attrs["Options"].get("com.docker.network.bridge.gateway_mode_ipv4") == "isolated",
        "Network ownership mismatch",
    )
    broker = client.containers.get(os.environ["HOSTNAME"])
    if net.name not in broker.attrs["NetworkSettings"]["Networks"]:
        net.connect(broker)
    return net


def volume(client, scope, mount):
    import docker

    snapshot = mount.get("snapshot")
    suffix = "snap-" + digest(snapshot) if snapshot else "data-" + mount["source"]
    vol = "sb-" + scope + "-" + suffix
    try:
        obj = client.volumes.get(vol)
        require(obj.attrs["Labels"].get(SCOPE) == scope, "Volume ownership mismatch")
    except docker.errors.NotFound:
        obj = client.volumes.create(vol, labels={SCOPE: scope})
        if snapshot:
            broker = client.containers.get(os.environ["HOSTNAME"])
            helper = client.containers.create(
                broker.image.id,
                command=["true"],
                network_mode="none",
                cap_drop=["ALL"],
                volumes={vol: {"bind": "/snapshot", "mode": "rw"}},
            )
            try:
                require(helper.put_archive("/snapshot", archive(snapshot["files"]).read()))
            except Exception:
                helper.remove(force=True)
                obj.remove()
                raise
            helper.remove(force=True)
    result = {
        "type": "volume",
        "source": suffix,
        "target": mount["target"],
        "read_only": mount["read_only"],
    }
    if snapshot and not snapshot["directory"]:
        result["volume"] = {"subpath": next(iter(snapshot["files"]))}
    return suffix, vol, result


def remove_volumes(client, body):
    scope = body["scope"]
    owned = set()
    for service_spec in body["services"].values():
        for mount in service_spec["volumes"]:
            suffix = (
                "snap-" + digest(mount["snapshot"])
                if "snapshot" in mount
                else "data-" + mount["source"]
            )
            owned.add("sb-" + scope + "-" + suffix)
    for volume_obj in client.volumes.list(filters={"label": SCOPE + "=" + scope}):
        if volume_obj.name in owned and (volume_obj.attrs.get("Labels") or {}).get(SCOPE) == scope:
            volume_obj.remove()


def compose(client, key, body, pins, action, targets, db, orphans=False):
    scope = body["scope"]
    require(action in ("up", "start", "stop", "down", "restart", "ps", "logs"))
    require(isinstance(targets, list) and all(name(t) in body["services"] for t in targets))
    require(action != "down" or not targets)
    network = "sb-" + scope
    model = {
        "services": {},
        "networks": {"default": {"external": True, "name": network}},
        "volumes": {},
    }
    for n, original in body["services"].items():
        s = dict(original)
        s.pop("mapped")
        s["labels"] = {LABEL: key, SCOPE: scope}
        mounts = s.pop("volumes")
        build = s.pop("build", None)
        if action == "up":
            if build:
                cache = digest([build, pins[build["base"]]])
                db.execute("CREATE TABLE IF NOT EXISTS builds(hash TEXT PRIMARY KEY,image TEXT)")
                previous = db.execute("SELECT image FROM builds WHERE hash=?", (cache,)).fetchone()
                if previous:
                    import docker

                    try:
                        s["image"] = client.images.get(previous[0]).id
                    except docker.errors.ImageNotFound:
                        previous = None
                if not previous:
                    s["image"] = build_image(client, build, pins)
                    db.execute("INSERT OR REPLACE INTO builds VALUES(?,?)", (cache, s["image"]))
                db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?)", (key, n, s["image"]))
                db.commit()
            else:
                s["image"] = pins[s["image"]]
                ensure(client, s["image"])
            for mount in mounts:
                suffix, vol, entry = volume(client, scope, mount)
                model["volumes"][suffix] = {"external": True, "name": vol}
                s.setdefault("volumes", []).append(entry)
        else:
            s["image"] = "scratch"
        model["services"][n] = s
    opts = {
        "up": ["-d", "--no-build", "--pull", "never", "--remove-orphans"],
        "down": ["--remove-orphans"] if orphans else [],
        "logs": ["--tail", "100", "--no-color"],
    }.get(action, [])
    result = subprocess.run(
        ["docker", "compose", "-p", network, "-f", "-", action, *opts, *targets],
        input=canonical(model).replace("$", "$$"),
        text=True,
        capture_output=True,
        timeout=1800,
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": "/tmp",
            "COMPOSE_DISABLE_ENV_FILE": "1",
        },
        cwd="/tmp",
    )
    require(
        not result.returncode,
        f"Compose {action} failed (exit {result.returncode}). Check compose ps and service logs.",
    )
    return (result.stdout + result.stderr)[-65536:]


def probe_policy(project_name, spec):
    fields(spec, "service image entrypoint command target snapshot")
    image = reference(spec["image"])
    service_name = name(spec["service"])
    target = spec["target"]
    require(
        re.fullmatch(r"/[a-zA-Z0-9_-]+", target)
        and target
        not in ("/proc", "/sys", "/dev", "/etc", "/tmp", "/run", "/usr", "/bin", "/lib", "/var"),
        "Use a dedicated top-level source directory",
    )
    command = args(spec["command"])
    require(
        spec["entrypoint"] == "php" and command and len(command) >= 2 and command[0] == "-n",
        "Only isolated php -n script probes are supported",
    )
    snapshot = spec["snapshot"]
    sources = files(snapshot)
    require(snapshot["directory"] and all(p.endswith(".php") for p in sources))
    require(
        command[1].startswith(target + "/") and command[1][len(target) + 1 :] in sources,
        "The script must be in the read-only PHP snapshot",
    )
    service = {
        "image": image,
        "entrypoint": ["php"],
        "command": command,
        "network_mode": "none",
        "user": "1000:1000",
        "read_only": True,
        "volumes": [{"target": target, "snapshot": snapshot, "read_only": True}],
    }
    return {
        "scope": "probe-" + name(project_name),
        "services": {service_name: service},
        "images": [image],
    }


def run_probe(client, key, body, pins, scope):
    spec = next(iter(body["services"].values()))
    image = ensure(client, pins[spec["image"]])
    mount = spec["volumes"][0]
    _, vol, _ = volume(client, scope, mount)
    try:
        job = client.containers.create(
            image.id,
            entrypoint=spec["entrypoint"],
            command=spec["command"],
            user=spec["user"],
            read_only=True,
            network_mode="none",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            nano_cpus=10**9,
            mem_limit="512m",
            pids_limit=64,
            healthcheck={"test": ["NONE"]},
            labels={LABEL: key, SCOPE: scope},
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=64m,mode=1777"},
            volumes={vol: {"bind": mount["target"], "mode": "ro"}},
            log_config={"Type": "json-file", "Config": {"max-size": "1m", "max-file": "1"}},
        )
        try:
            job.start()
            code = job.wait(timeout=60)["StatusCode"]
            return {
                "exit": code,
                "stdout": job.logs(stdout=True, stderr=False)[-65536:].decode(errors="replace"),
                "stderr": job.logs(stdout=False, stderr=True)[-65536:].decode(errors="replace"),
            }
        finally:
            job.remove(force=True, v=True)
    finally:
        client.volumes.get(vol).remove()

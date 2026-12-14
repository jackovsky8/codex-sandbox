"""Small Docker-compatible surface for one sandbox. No generic daemon forwarding."""

from datetime import datetime
import json
import re
import selectors
import socket
import socketserver
import struct
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

if __package__:
    from . import approvals as store, engine
else:
    import approvals as store, engine
from contextlib import closing

require = store.require
API = "1.47"
LOCK = threading.RLock()
TTL = 4 * 3600
RELAYS = {}
PROBES = {}
ADDRESS = None
CLIENT = None
CATALOG = {}
TC = "local.sandbox.tc"


class Pipe(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            with (
                socket.create_connection(self.server.destination, timeout=5) as other,
                selectors.DefaultSelector() as selector,
            ):
                self.request.settimeout(30)
                other.settimeout(30)
                selector.register(other, selectors.EVENT_READ, self.request)
                selector.register(self.request, selectors.EVENT_READ, other)
                while events := selector.select(300):
                    for key, _ in events:
                        chunk = key.fileobj.recv(65536)
                        if not chunk:
                            return
                        key.data.sendall(chunk)
        except OSError:
            return


class Ports(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def mappings(item, ports):
    if not ports:
        return {}
    net = "sb-" + item.labels[engine.SCOPE]
    address = item.attrs["NetworkSettings"]["Networks"][net]["IPAddress"]
    require(address and item.status == "running", "Container not ready")
    result = {}
    for port in ports:
        k = item.id, port
        if k not in RELAYS:
            require(len(RELAYS) < 64, "Port quota exceeded")
            listener = Ports((ADDRESS, 0), Pipe)
            listener.destination = (address, port)
            threading.Thread(target=listener.serve_forever, args=(0.1,), daemon=True).start()
            RELAYS[k] = listener
        result[f"{port}/tcp"] = [{"HostIp": ADDRESS, "HostPort": str(RELAYS[k].server_address[1])}]
    return result


def probe_port(cmd, ports):
    # Recognize the single-port Testcontainers readiness request only. Never run it.
    require(
        isinstance(cmd, list)
        and len(cmd) == 3
        and cmd[:2] == ["/bin/sh", "-c"]
        and isinstance(cmd[2], str),
        "Docker exec disabled",
    )
    for port in ports:
        expected = (
            f"while true; do ( true && ( grep -i ':0*{port:x}' /proc/net/tcp* || "
            f"nc -vz -w 1 localhost {port} || /bin/bash -c '</dev/tcp/localhost/{port}' )"
            " ) && exit 0 || sleep 0.1; done"
        )
        if cmd[2].replace(" ", "") == expected.replace(" ", ""):
            return port
    raise ValueError("Only the standard single-port readiness check is supported")


def register_probe(client, cid, data):
    require(data.pop("containerId", cid) == cid, "Container ID mismatch")
    engine.fields(
        data,
        "Cmd AttachStdout AttachStderr AttachStdin Tty Privileged User WorkingDir Env DetachKeys",
    )
    require(
        not any(
            value for k, value in data.items() if k not in ("Cmd", "AttachStdout", "AttachStderr")
        ),
        "Docker exec disabled",
    )
    item = owned(client, cid)
    with store.journal() as db:
        require(authorized(db, item.labels[engine.LABEL]), "Authorization expired")
        ports = tc_ports(db, item)
    port = probe_port(data["Cmd"], ports)
    mappings(item, [port])
    now = time.monotonic()
    for ident, record in list(PROBES.items()):
        if record["expires"] < now:
            del PROBES[ident]
    require(len(PROBES) < 64, "Readiness check quota exceeded")
    ident = uuid.uuid4().hex + uuid.uuid4().hex
    PROBES[ident] = {
        "key": (cid, port),
        "relay": RELAYS[cid, port],
        "expires": now + 90,
        "state": "created",
    }
    return ident


def readiness(ident, op, data):
    # Wait outside the global Docker API lock. Stop/restart invalidates the relay.
    with LOCK:
        probe = PROBES.get(ident)
        require(probe and probe["expires"] > time.monotonic(), "Unknown readiness check")
        if op == "json":
            require(not data and probe["state"] == "finished")
            del PROBES[ident]
            return {
                "ID": ident,
                "Running": False,
                "ExitCode": probe["exit"],
                "ContainerID": probe["key"][0],
            }
        require(data.pop("execId", ident) == ident, "Readiness check ID mismatch")
        engine.fields(data, "Detach Tty ConsoleSize stdin")
        require(not any(data.values()) and probe["state"] == "created")
        probe["state"] = "waiting"
    deadline = time.monotonic() + 55
    code = 1
    while time.monotonic() < deadline:
        with LOCK:
            if RELAYS.get(probe["key"]) is not probe["relay"]:
                break
        try:
            with socket.create_connection(probe["relay"].destination, timeout=1):
                code = 0
                break
        except OSError:
            time.sleep(0.25)
    with LOCK:
        probe.update(state="finished", exit=code)
    return b""


def forget(cid):
    for k in list(RELAYS):
        if k[0] == cid:
            listener = RELAYS.pop(k)
            listener.shutdown()
            listener.server_close()


def active(db, key):
    return db.execute("SELECT 1 FROM requests WHERE id=? AND status='approved'", (key,)).fetchone()


def request(body):
    with store.journal() as db:
        k, status, pins = store.submit(db, body)
    if status in ("rejected", "revoked"):
        raise ValueError(f"Denied request {k[:12]}. Review denied requests in make approvals.")
    if status != "approved":
        details = [f"Approval required: {k[:12]} (make approval-show REQUEST={k[:12]})"]
        for service, spec in body.get("services", {}).items():
            options = [
                field
                for field in (
                    "command",
                    "entrypoint",
                    "healthcheck",
                    "environment",
                    "volumes",
                    "mapped",
                    "build",
                )
                if spec.get(field)
            ]
            details.append(
                f"  {service}: {spec.get('image', 'offline build')}  " + ", ".join(options)
            )
        raise ValueError("\n".join(details))
    return k, pins


def owned(client, ident):
    require(re.fullmatch("[a-f0-9]{64}", ident), "Full instance ID required")
    item = client.containers.get(ident)
    require(
        item.id == ident
        and item.labels.get(TC) == "1"
        and item.name == "sb-" + item.labels[engine.SCOPE]
        and item.attrs["HostConfig"]["NetworkMode"] == item.name,
        "Not a managed test instance",
    )
    return item


def instances(client):
    return client.containers.list(all=True, filters={"label": engine.LABEL})


def tc_policy(data):
    # Validate semantic input and discard client defaults. Never pass HostConfig through.
    fields = "Image Env Cmd Entrypoint ExposedPorts HostConfig Labels AttachStdin AttachStdout AttachStderr Tty OpenStdin StdinOnce NetworkDisabled Hostname Domainname User WorkingDir Volumes NetworkingConfig StopTimeout StopSignal MacAddress ArgsEscaped Healthcheck Shell OnBuild PortSpecs"
    engine.fields(data, fields)
    for k, v in data.items():
        if (
            k
            not in (
                "Image",
                "Env",
                "Cmd",
                "Entrypoint",
                "ExposedPorts",
                "HostConfig",
                "Labels",
                "AttachStdout",
                "AttachStderr",
                "NetworkingConfig",
            )
            and v
        ):
            raise ValueError("Unsupported container option: " + k)
    network = data.get("NetworkingConfig") or {}
    engine.fields(network, "EndpointsConfig")
    require(not network.get("EndpointsConfig"), "Custom networks are disabled")
    host = data.get("HostConfig") or {}
    for k, v in host.items():
        if k in ("PublishAllPorts", "PortBindings"):
            continue
        if k == "NetworkMode" and v in ("default", "bridge"):
            continue
        if k == "RestartPolicy" and v in ({"Name": "no", "MaximumRetryCount": 0}, {"Name": "no"}):
            continue
        if k == "LogConfig" and isinstance(v, dict) and not v.get("Type") and not v.get("Config"):
            continue
        require(not v, "Unsupported host option: " + k)
    exposed = data.get("ExposedPorts") or {}
    require(isinstance(exposed, dict) and len(exposed) <= 8)
    ports = []
    for p in exposed:
        require(re.fullmatch(r"[0-9]{1,5}/tcp", p))
        ports.append(engine.port(int(p.split("/")[0])))
    for p, bindings in (host.get("PortBindings") or {}).items():
        require(p in exposed)
        for binding in bindings or []:
            engine.fields(binding, "HostIp HostPort")
            require(
                binding.get("HostIp") in (None, "", "127.0.0.1")
                and binding.get("HostPort") in (None, "", "0"),
                "Only automatic sandbox ports are supported",
            )
    env = {}
    for kv in data.get("Env") or []:
        k, sep, v = kv.partition("=")
        require(sep and k not in env, "Ambiguous environment")
        env[k] = v
    ref = store.reference(data["Image"])
    return {
        "scope": "test-" + store.digest(ref)[:12],
        "images": [ref],
        "command": engine.args(data.get("Cmd")) or None,
        "entrypoint": engine.args(data.get("Entrypoint")),
        "environment": engine.environment(env),
        "ports": sorted(ports),
        "limits": engine.LIMITS,
        "user": "1000:1000",
    }


def compatible(client, body):
    ref = body["images"][0]
    for spec, pin in CATALOG.values():
        if ref not in (store.reference(spec["image"]), store.reference(pin)):
            continue
        if (
            body["ports"] != [spec["port"]]
            or body["entrypoint"] is not None
            or body["command"] not in (None, spec.get("command"))
        ):
            continue
        if not all(spec.get("environment", {}).get(k) == v for k, v in body["environment"].items()):
            continue
        return "catalog-" + store.digest([spec, pin]), store.reference(pin), spec
    key, pins = request(body)
    return key, pins[ref], body


def authorized(db, key):
    return active(db, key) or any(
        key == "catalog-" + store.digest([spec, pin]) for spec, pin in CATALOG.values()
    )


def create_tc(client, data):
    body = tc_policy(data)
    key, ref, spec = compatible(client, body)
    labels = {
        k: v
        for k, v in (data.get("Labels") or {}).items()
        if k.startswith("org.testcontainers") and isinstance(v, str)
    }
    image = engine.ensure(client, ref)
    scope = "tc-" + uuid.uuid4().hex
    with store.journal() as db:
        require(authorized(db, key), "Policy revoked")
        existing = instances(client)
        require(
            len(existing) < 24 and sum(x.labels.get(engine.LABEL) == key for x in existing) < 8,
            "Instance quota exceeded",
        )
        net = engine.managed_network(client, scope)
        labels.update(
            {TC: "1", engine.LABEL: key, engine.SCOPE: scope, engine.CREATED: str(time.time())}
        )
        item = client.containers.create(
            image.id,
            name=net.name,
            network=net.name,
            labels=labels,
            command=spec.get("command"),
            entrypoint=spec.get("entrypoint"),
            environment=spec.get("environment", {}),
            user=spec.get("user", "1000:1000"),
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=256,
            nano_cpus=1000000000,
            mem_limit=spec.get("memory", "1024m"),
            tmpfs={
                "/tmp": "rw,nosuid,nodev,size=128m,mode=1777",
                "/var/run/postgresql": "rw,nosuid,nodev,size=16m,mode=1777",
            },
            log_config={"type": "local", "config": {"max-size": "5m", "max-file": "2"}},
        )
    return item


def tc_ports(db, item):
    key = item.labels[engine.LABEL]
    if key.startswith("catalog-"):
        return [
            next(s["port"] for s, p in CATALOG.values() if key == "catalog-" + store.digest([s, p]))
        ]
    return store.lookup(db, key)[1]["ports"]


def image_info(client, ref):
    ref = store.reference(ref)
    for spec, pin in CATALOG.values():
        if ref in (store.reference(spec["image"]), store.reference(pin)):
            return engine.ensure(client, store.reference(pin))
    _, pins = request({"scope": "image-" + store.digest(ref)[:12], "images": [ref]})
    return engine.ensure(client, pins[ref])


def release(client, scope):
    import docker

    try:
        net = client.networks.get("sb-" + scope)
        if net.attrs.get("Labels", {}).get(engine.SCOPE) != scope:
            return
        import os

        # Stopped containers may still reference the network without an active endpoint.
        if client.containers.list(all=True, filters={"label": engine.SCOPE + "=" + scope}):
            return
        broker = client.containers.get(os.environ["HOSTNAME"])
        peers = net.attrs.get("Containers") or {}
        if set(peers) - {broker.id}:
            return
        if broker.id in peers or net.name in broker.attrs["NetworkSettings"]["Networks"]:
            net.disconnect(broker)
        broker.reload()
        net.reload()
        if net.name in broker.attrs["NetworkSettings"]["Networks"] or net.attrs.get("Containers"):
            return
        net.remove()
    except docker.errors.NotFound:
        pass
    except docker.errors.APIError as exc:
        if exc.status_code != 409:
            raise
        # A concurrent attachment won the race. The periodic cleaner will retry.


def launch(client, data):
    action = data["action"]
    engine.fields(
        data, "action project targets " + {"down": "volumes orphans", "up": "model"}.get(action, "")
    )
    require(all(type(data.get(k, False)) is bool for k in ("volumes", "orphans")))
    scope = "compose-" + engine.name(data["project"])
    if data.get("volumes"):
        require(
            scope.startswith("compose-disposable-"),
            "Volume cleanup requires a disposable- project name",
        )
    if action == "up":
        body = engine.project(data["model"])
        require(body["scope"] == scope)
        key, pins = request(body)
    with store.journal() as db:
        row = db.execute("SELECT id FROM projects WHERE scope=?", (scope,)).fetchone()
        if action != "up":
            require(row, "Unknown project")
            key, body, _, pins = store.lookup(db, row[0])
        require(active(db, key), "Approval revoked")
        if action == "up":
            require(not row or row[0] == key, "Run compose down before switching project policies")
            others = [c for c in instances(client) if c.labels.get(engine.SCOPE) != scope]
            require(len(others) + len(body["services"]) <= 24, "Instance quota exceeded")
            db.execute("INSERT OR REPLACE INTO projects VALUES(?,?)", (scope, key))
            db.commit()
        if action == "wait":
            targets = data["targets"]
            require(
                isinstance(targets, list)
                and len(targets) == 1
                and engine.name(targets[0]) in body["services"],
                "Specify one approved service",
            )
            jobs = [
                c
                for c in instances(client)
                if c.labels.get(engine.SCOPE) == scope
                and c.labels.get(engine.LABEL) == key
                and c.labels.get("com.docker.compose.service") == targets[0]
            ]
            require(len(jobs) == 1, "Expected one service instance")
            state = jobs[0].attrs["State"]
            require(state["Status"] in ("running", "created", "exited"), "Unexpected service state")
            return {
                "exit": state["ExitCode"] if state["Status"] == "exited" else None,
                "id": jobs[0].id,
            }
        if action in ("down", "stop", "restart", "up"):
            for previous in instances(client):
                if previous.labels.get(engine.SCOPE) == scope:
                    forget(previous.id)
        if action in ("up", "start"):
            engine.managed_network(client, scope)
        output = engine.compose(
            client, key, body, pins, action, data.get("targets", []), db, data.get("orphans", False)
        )
        if action == "down":
            if data.get("volumes"):
                engine.remove_volumes(client, body)
            db.execute("DELETE FROM projects WHERE scope=?", (scope,))
            release(client, scope)
        for item in instances(client):
            if item.labels.get(engine.LABEL) != key:
                continue
            if item.status != "running":
                forget(item.id)
                continue
            service = item.labels["com.docker.compose.service"]
            for port, targets in mappings(item, body["services"][service]["mapped"]).items():
                output += "\n" + service + " " + port + " -> broker:" + targets[0]["HostPort"]
        return output


def reap(client):
    import docker

    with store.journal() as db:
        items = instances(client)
        live = set()
        active_scopes = set()
        for item in items:
            key = item.labels[engine.LABEL]
            created = item.labels.get(engine.CREATED)
            stamp = (
                float(created)
                if created
                else datetime.fromisoformat(
                    item.attrs["Created"].replace("Z", "+00:00")
                ).timestamp()
            )
            if not authorized(db, key) or time.time() - stamp > TTL:
                try:
                    item.remove(force=True, v=True)
                except docker.errors.NotFound:
                    pass
            elif item.status == "running":
                live.add(item.id)
                active_scopes.add(item.labels[engine.SCOPE])
        for cid, _ in list(RELAYS):
            if cid not in live:
                forget(cid)
        for net in client.networks.list(filters={"label": engine.SCOPE}):
            scope = net.attrs["Labels"][engine.SCOPE]
            if scope in active_scopes:
                engine.managed_network(client, scope)
            elif (
                scope.startswith("tc-")
                or not db.execute("SELECT 1 FROM projects WHERE scope=?", (scope,)).fetchone()
            ):
                release(client, scope)


def cleaner():
    while True:
        try:
            with LOCK, closing(CLIENT()) as c:
                reap(c)
        except Exception as exc:
            print("Instance cleanup:", type(exc).__name__, flush=True)
        time.sleep(30)


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def send(self, status, data=None, typ="application/json"):
        raw = (
            b"" if data is None else data if isinstance(data, bytes) else json.dumps(data).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("API-Version", API)
        self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def handle_api(self):
        try:
            require(
                not self.headers.get("Transfer-Encoding")
                and len(self.headers.get_all("Content-Length", [])) <= 1
            )
            n = int(self.headers.get("Content-Length", "0"))
            require(0 <= n <= store.MAX and (not n or self.command == "POST"))
            raw = self.rfile.read(n)
            require(len(raw) == n)
            data = json.loads(raw) if raw else {}
            require(isinstance(data, dict))
            url = urlsplit(self.path)
            path = re.sub(r"^/v1\.\d+/", "/", unquote(url.path))
            query = parse_qs(url.query)
            if path == "/_ping" and self.command in ("HEAD", "GET"):
                return self.send(200, b"OK", "text/plain")
            if path == "/version" and self.command == "GET":
                return self.send(
                    200,
                    {
                        "ApiVersion": API,
                        "MinAPIVersion": "1.24",
                        "Version": "27.5.1",
                        "Os": "linux",
                        "Arch": "amd64",
                        "Platform": {"Name": "Sandbox broker"},
                    },
                )
            if path == "/info" and self.command == "GET":
                return self.send(
                    200,
                    {
                        "OSType": "linux",
                        "ServerVersion": "27.5.1",
                        "Name": "sandbox",
                        "MemTotal": 1073741824,
                        "NCPU": 1,
                        "OperatingSystem": "Linux",
                    },
                )
            probe = re.fullmatch(r"/exec/([0-9a-f]{64})/(start|json)", path)
            if probe:
                require(not query and self.command == ("POST" if probe[2] == "start" else "GET"))
                result = readiness(probe[1], probe[2], data)
                return self.send(
                    200,
                    result,
                    "application/vnd.docker.raw-stream"
                    if probe[2] == "start"
                    else "application/json",
                )
            with LOCK, closing(CLIENT()) as client:
                self.dispatch(client, path, query, data)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError) as e:
            self.send(
                403,
                {
                    "message": str(e)[:2048]
                    if type(e) == ValueError
                    else "Invalid or unsupported request"
                },
            )
        except Exception as exc:
            code = getattr(exc, "status_code", 500)
            self.send(
                404 if code == 404 else 503,
                {
                    "message": "Resource unavailable"
                    if code == 404
                    else "Sandbox operation failed: " + type(exc).__name__
                },
            )

    do_GET = do_POST = do_HEAD = do_DELETE = handle_api

    def dispatch(self, c, path, q, data):
        method = self.command
        if path == "/fixtures/chunk" and method == "POST":
            from fixtures import put

            require(not q)
            put(data)
            return self.send(200, {"accepted": True})
        if path == "/browser" and method == "POST":
            from browser import endpoint

            require(not data and not q)
            return self.send(200, endpoint())
        if path == "/projects" and method == "POST":
            if data.get("action") == "run":
                engine.fields(data, "action project probe")
                body = engine.probe_policy(data["project"], data["probe"])
                key, pins = request(body)
                require(len(instances(c)) < 24, "Instance quota exceeded")
                return self.send(
                    200, engine.run_probe(c, key, body, pins, "probe-" + uuid.uuid4().hex)
                )
            output = launch(c, data)
            return self.send(200, output if data["action"] == "wait" else {"message": output})
        if (
            path in ("/networks/prune", "/volumes/prune", "/images/prune", "/containers/prune")
            and method == "POST"
        ):
            filters = json.loads(q.get("filters", ["{}"])[0])
            require(
                any(
                    re.fullmatch(r"org\.testcontainers\.sessionId=[0-9a-f-]{36}", v)
                    for v in filters.get("label", [])
                ),
                "Global cleanup denied",
            )
            # Session containers are removed individually. Never forward a daemon prune.
            return self.send(200, {path.split("/")[1].title() + "Deleted": [], "SpaceReclaimed": 0})
        probe = re.fullmatch(r"/containers/([0-9a-f]{64})/exec", path)
        if probe:
            require(method == "POST" and not q)
            return self.send(201, {"Id": register_probe(c, probe[1], data)})
        if path == "/containers/create" and method == "POST":
            item = create_tc(c, data)
            return self.send(201, {"Id": item.id, "Warnings": []})
        if path == "/images/create" and method == "POST":
            require(not data and set(q) <= {"fromImage", "tag", "platform"})
            ref = q["fromImage"][0]
            if "tag" in q:
                ref += ("@" if q["tag"][0].startswith("sha256:") else ":") + q["tag"][0]
            image_info(c, ref)
            return self.send(200, {"status": "Pinned image ready"})
        if path in ("/images/json", "/networks") and method == "GET":
            return self.send(200, [])
        if path.startswith("/images/") and path.endswith("/json") and method == "GET":
            ref = path[8:-5]
            if re.fullmatch("sha256:[0-9a-f]{64}", ref):
                require(any(i.attrs["Image"] == ref for i in instances(c)), "Unknown image ID")
                return self.send(
                    200, {"Id": ref, "Config": {}, "Architecture": "amd64", "Os": "linux"}
                )
            image = image_info(c, ref)
            return self.send(
                200,
                {
                    "Id": image.id,
                    "RepoTags": [ref],
                    "Config": {},
                    "Architecture": "amd64",
                    "Os": "linux",
                },
            )
        if path == "/containers/json" and method == "GET":
            filters = json.loads(q.get("filters", ["{}"])[0])
            engine.fields(filters, "label")
            labels = [pair.partition("=") for pair in filters.get("label", [])]
            return self.send(
                200,
                [
                    {
                        "Id": i.id,
                        "Names": ["/" + i.name],
                        "Labels": i.labels,
                        "State": i.status,
                        "ImageID": i.attrs["Image"],
                        "Ports": [],
                    }
                    for i in instances(c)
                    if i.labels.get(TC)
                    and all(k in i.labels and (not sep or i.labels[k] == v) for k, sep, v in labels)
                    and (i.status == "running" or q.get("all", [""])[0] in ("1", "true"))
                ],
            )
        match = re.fullmatch(
            r"/containers/([0-9a-f]{64})(?:/(json|logs|start|stop|restart|kill))?", path
        )
        require(match and not data, "Docker operation denied")
        item = owned(c, match[1])
        op = match[2]
        if op == "kill":
            require(not q, "Custom signals disabled")
            op = "stop"
        with store.journal() as db:
            require(authorized(db, item.labels[engine.LABEL]), "Authorization expired")
            if method == "POST" and op in ("start", "restart", "stop"):
                forget(item.id)
                if op == "stop":
                    item.stop(timeout=5)
                else:
                    if op == "restart":
                        item.restart(timeout=5)
                    elif item.status != "running":
                        item.start()
                    item.reload()
                    if item.status == "running":
                        mappings(item, tc_ports(db, item))
                return self.send(204)
            if method == "GET" and op == "json":
                attrs = item.attrs
                ports = mappings(item, tc_ports(db, item)) if item.status == "running" else {}
                return self.send(
                    200,
                    {
                        "Id": item.id,
                        "Name": "/" + item.name,
                        "Image": attrs["Image"],
                        "Config": {
                            "Labels": item.labels,
                            "Tty": False,
                            "ExposedPorts": {p: {} for p in ports},
                        },
                        "HostConfig": {"NetworkMode": "bridge"},
                        "State": attrs["State"],
                        "NetworkSettings": {"Ports": ports, "Networks": {}},
                    },
                )
            if method == "GET" and op == "logs":
                log = item.logs(tail=200)[-65536:]
                return self.send(
                    200,
                    struct.pack(">BxxxI", 1, len(log)) + log,
                    "application/vnd.docker.raw-stream",
                )
            if method == "DELETE" and not op:
                forget(item.id)
                item.remove(force=True, v=True)
                release(c, item.labels[engine.SCOPE])
                return self.send(204)
        raise ValueError("Docker operation denied")


def serve(client, policies, images):
    global CLIENT, ADDRESS, CATALOG
    import os

    CLIENT = client
    CATALOG = {k: (s, images[k]) for k, s in policies.items()}
    with closing(client()) as c:
        networks = c.containers.get(os.environ["HOSTNAME"]).attrs["NetworkSettings"]["Networks"]
        ADDRESS = networks[os.environ.get("CONTROL_NETWORK", "codex-sandbox_control")]["IPAddress"]
    server = ThreadingHTTPServer((ADDRESS, 2375), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=cleaner, daemon=True).start()
    return ADDRESS

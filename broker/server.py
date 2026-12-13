import hashlib
import json, os, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import docker
from contextlib import closing
from docker.errors import NotFound

NETWORK = os.environ.get("NETWORK", "codex-sandbox-services")
LABEL = "local.codex-sandbox.managed"
TTL = 4 * 3600
if __package__:
    from . import policy
else:
    import policy

POLICIES = {}
IMAGES = {}
# Filesystem exceptions are broker-owned and never supplied by a caller.
TMPFS = {
    "postgres": {
        "/var/lib/postgresql/data": "rw,nosuid,nodev,size=512m,uid=999,gid=999,mode=0700",
        "/var/run/postgresql": "rw,nosuid,nodev,size=16m,uid=999,gid=999,mode=0775",
    },
    "redis": {"/data": "rw,nosuid,nodev,size=128m,uid=999,gid=999"},
    "keycloak": {"/opt/keycloak/data": "rw,nosuid,nodev,size=256m,uid=1000,gid=0,mode=0770"},
}
LOCK = threading.RLock()
VERSION = "local.codex-sandbox.policy"


def catalog():
    with open("/config/approved.json") as f:
        try:
            return policy.parse(json.load(f))
        except ValueError as exc:
            raise RuntimeError("Invalid approved catalog") from exc


def version(name):
    return hashlib.sha256(
        json.dumps([POLICIES[name], IMAGES[name]], sort_keys=True).encode()
    ).hexdigest()


def client():
    return docker.from_env(timeout=600)


def cname(name):
    return "codex-sandbox-dep-" + name


def owned(c, name):
    item = c.containers.get(cname(name))
    if item.labels.get(LABEL) != name or item.attrs["HostConfig"]["NetworkMode"] != NETWORK:
        raise RuntimeError("Container ownership mismatch")
    return item


def describe(item, name):
    return {
        "service": name,
        "hostname": name,
        "port": POLICIES[name]["port"],
        "status": item.status,
    }


def start(c, name):
    try:
        image = c.images.get(IMAGES[name])
    except NotFound:
        c.api.pull(IMAGES[name])
        image = c.images.get(IMAGES[name])
    try:
        old = owned(c, name)
        if (
            old.status == "running"
            and old.attrs["Image"] == image.id
            and old.labels.get(VERSION) == version(name)
        ):
            return describe(old, name)
        old.remove(force=True, v=True)
    except NotFound:
        pass
    spec = POLICIES[name]
    opts = {k: spec[k] for k in ("environment", "command") if k in spec}
    opts["user"] = spec.get("user", "1000:1000")
    tmpfs = {**TMPFS.get(name, {}), "/tmp": "rw,nosuid,nodev,size=128m,mode=1777"}
    net = c.networks.get(NETWORK)
    if (
        not net.attrs.get("Internal")
        or net.attrs.get("Options", {}).get("com.docker.network.bridge.gateway_mode_ipv4")
        != "isolated"
    ):
        raise RuntimeError("Unsafe network")
    # Create attached only to the isolated network, with an explicit DNS alias.
    endpoint = c.api.create_endpoint_config(aliases=[name])
    networking = c.api.create_networking_config({NETWORK: endpoint})
    host = c.api.create_host_config(
        network_mode=NETWORK,
        cap_drop=["ALL"],
        security_opt=["no-new-privileges:true"],
        privileged=False,
        pids_limit=256,
        nano_cpus=1000000000,
        read_only=name in ("postgres", "redis"),
        mem_limit=spec["memory"],
        tmpfs=tmpfs,
        log_config={"type": "json-file", "config": {"max-size": "10m", "max-file": "2"}},
    )
    result = c.api.create_container(
        image.id,
        name=cname(name),
        labels={
            LABEL: name,
            VERSION: version(name),
            "local.codex-sandbox.created": str(time.time()),
        },
        host_config=host,
        networking_config=networking,
        **opts,
    )
    item = c.containers.get(result["Id"])
    try:
        item.start()
        item.reload()
        return describe(item, name)
    except Exception:
        item.remove(force=True, v=True)
        raise


def initialize(c):
    for item in c.containers.list(all=True, filters={"label": LABEL}):
        name = item.labels.get(LABEL)
        if (
            name
            and item.name == cname(name)
            and item.attrs["HostConfig"]["NetworkMode"] == NETWORK
            and (name not in POLICIES or item.labels.get(VERSION) != version(name))
        ):
            item.remove(force=True, v=True)


def cleanup():
    while True:
        try:
            with LOCK, closing(client()) as c:
                for item in c.containers.list(all=True, filters={"label": LABEL}):
                    name = item.labels.get(LABEL)
                    if (
                        name not in POLICIES
                        or item.name != cname(name)
                        or item.attrs["HostConfig"]["NetworkMode"] != NETWORK
                    ):
                        continue
                    created = item.labels.get("local.codex-sandbox.created", "")
                    if (
                        re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", created)
                        and time.time() - float(created) > TTL
                    ):
                        item.remove(force=True, v=True)
        except Exception as e:
            print("cleanup:", type(e).__name__, flush=True)
        time.sleep(30)


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def respond(self, status, data):
        payload = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def handle_request(self):
        if self.headers.get_all("Transfer-Encoding") or self.headers.get_all(
            "Content-Length", []
        ) not in ([], ["0"]):
            return self.respond(400, {"error": "Request body forbidden"})
        if self.path == "/services" and self.command == "GET":
            return self.respond(200, {"services": list(POLICIES)})
        m = re.fullmatch(rf"/containers/({policy.NAME})(/logs)?", self.path)
        if not m or m[1] not in POLICIES:
            return self.respond(404, {"error": "Unknown endpoint or service"})
        name = m[1]
        if m[2] and self.command != "GET":
            return self.respond(405, {"error": "Method forbidden"})
        try:
            with LOCK, closing(client()) as c:
                if self.command == "POST":
                    return self.respond(200, start(c, name))
                item = owned(c, name)
                if self.command == "DELETE":
                    item.remove(force=True, v=True)
                    return self.respond(200, {"removed": name})
                if m[2]:
                    return self.respond(
                        200, {"logs": item.logs(tail=100).decode(errors="replace")[-32768:]}
                    )
                return self.respond(200, describe(item, name))
        except NotFound:
            return self.respond(404, {"error": "Container or approved image unavailable"})
        except Exception as e:
            print(type(e).__name__, flush=True)
            return self.respond(
                503, {"error": "Operation failed; ask administrator to inspect broker logs"}
            )

    do_GET = do_POST = do_DELETE = handle_request


if __name__ == "__main__":
    approved = catalog()
    POLICIES.update(approved["services"])
    IMAGES.update(approved["images"])
    with closing(client()) as c:
        initialize(c)
    threading.Thread(target=cleanup, daemon=True).start()
    import gateway

    control = gateway.serve(client, POLICIES, IMAGES)
    ThreadingHTTPServer((control, 8080), Handler).serve_forever()

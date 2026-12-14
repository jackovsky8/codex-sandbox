"""Private approval journal. Only the operator's Compose exec can change decisions."""

import base64
import contextlib
import difflib
import fcntl
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

ROOT = Path("/state")
MAX = 8 * 1024 * 1024
REGISTRIES = {"docker.io", "quay.io", "ghcr.io"}


def require(ok, message="Unsupported configuration"):
    if not ok:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def reference(value):
    require(
        isinstance(value, str)
        and len(value) <= 255
        and re.fullmatch(
            r"[a-z0-9][a-z0-9._/-]*(?::[a-zA-Z0-9_][a-zA-Z0-9_.-]*|@sha256:[0-9a-f]{64})", value
        ),
        "Use an explicit image tag or SHA256",
    )
    parts = value.split("@")[0].split(":")[0].split("/")
    require(all(re.fullmatch("[a-z0-9][a-z0-9._-]*", p) for p in parts))
    if len(parts) > 1 and ("." in parts[0] or parts[0] == "localhost"):
        require(
            parts[0] in REGISTRIES
            or re.fullmatch(
                r"mcr\.microsoft\.com/playwright(?::v1\.64\.1-noble|@sha256:[a-f0-9]{64})", value
            ),
            "Registry not permitted",
        )
    else:
        value = "docker.io/" + ("library/" if len(parts) == 1 else "") + value
    return value


def pin(api, ref):
    ref = reference(ref)
    if "@" in ref:
        return ref
    sha = api.inspect_distribution(ref)["Descriptor"]["digest"]
    return reference(ref.rsplit(":", 1)[0] + "@" + sha)


@contextlib.contextmanager
def journal():
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with contextlib.closing(sqlite3.connect(ROOT / "requests.db")) as db, db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, scope TEXT, body TEXT, status TEXT, pins TEXT, stamp INTEGER);
            CREATE TABLE IF NOT EXISTS artifacts(id TEXT, service TEXT, image TEXT, PRIMARY KEY(id,service));
            CREATE TABLE IF NOT EXISTS projects(scope TEXT PRIMARY KEY,id TEXT);
            CREATE TABLE IF NOT EXISTS events(stamp INTEGER, action TEXT, id TEXT);
            """)
            yield db


def record(db, action, key):
    db.execute("INSERT INTO events VALUES(?,?,?)", (int(time.time()), action, key))
    db.execute("DELETE FROM events WHERE rowid <= (SELECT max(rowid) FROM events)-2000")


def submit(db, body):
    raw = canonical(body)
    require(len(raw) <= MAX, "Snapshot exceeds 8 MiB")
    key = digest(body)
    row = db.execute("SELECT status,pins FROM requests WHERE id=?", (key,)).fetchone()
    if row:
        return key, row[0], json.loads(row[1])
    if body["scope"].startswith("compose-"):
        for (prior,) in db.execute(
            "SELECT id FROM requests WHERE scope=? AND status='pending'", (body["scope"],)
        ).fetchall():
            db.execute("DELETE FROM requests WHERE id=?", (prior,))
            record(db, "superseded", prior)
    count, size = db.execute(
        "SELECT count(*),coalesce(sum(length(body)),0) FROM requests WHERE status='pending'"
    ).fetchone()
    require(count < 100 and size + len(raw) <= 64 * 1024**2, "Approval queue full")
    db.execute(
        "INSERT INTO requests VALUES(?,?,?,'pending','{}',?)",
        (key, body["scope"], raw, int(time.time())),
    )
    record(db, "requested", key)
    return key, "pending", {}


def lookup(db, key):
    require(re.fullmatch("[a-f0-9]{12,64}", key), "Provide at least 12 hexadecimal characters")
    rows = db.execute(
        "SELECT id,body,status,pins FROM requests WHERE id LIKE ?", (key + "%",)
    ).fetchall()
    require(len(rows) == 1, "Unknown or ambiguous request")
    ident, raw, status, pins = rows[0]
    body = json.loads(raw)
    require(digest(body) == ident, "Request changed")
    return ident, body, status, json.loads(pins)


def summary(body):
    def scrub(x, field=""):
        if field == "services":
            return {k: scrub(v) for k, v in x.items()}
        if field == "files":
            return {
                k: v["sha256"]
                if isinstance(v, dict)
                else hashlib.sha256(base64.b64decode(v, validate=True)).hexdigest()
                for k, v in x.items()
            }
        if field == "environment":
            return {k: "<redacted> #" + digest(v)[:12] for k, v in x.items()}
        if isinstance(x, dict):
            return {k: scrub(v, k) for k, v in x.items()}
        if isinstance(x, list):
            result = []
            hide = False
            for v in x:
                secret = isinstance(v, str) and re.search(
                    r"(?i)(pass(word)?|secret|token|api[_-]?key|credential)", v
                )
                if isinstance(v, str) and (hide or secret and ("=" in v or " " in v)):
                    result.append("<redacted> #" + digest(v)[:12])
                else:
                    result.append(scrub(v))
                hide = bool(secret and v.startswith("-") and "=" not in v)
            return result
        return x

    return json.dumps(scrub(body), indent=2, sort_keys=True)


def decide(db, key, status, pins):
    old = "approved" if status == "revoked" else "pending"
    updated = db.execute(
        "UPDATE requests SET status=?,pins=?,stamp=? WHERE id=? AND status=?",
        (status, canonical(pins), int(time.time()), key, old),
    )
    require(updated.rowcount == 1, "Decision is stale")
    record(db, status, key)
    if status == "revoked":
        db.execute("DELETE FROM projects WHERE id=?", (key,))
        db.execute("DELETE FROM artifacts WHERE id=?", (key,))


def groups(db):
    result = {}
    for key, raw, state, pins in db.execute(
        "SELECT id,body,status,pins FROM requests ORDER BY stamp,id"
    ):
        body = json.loads(raw)
        require(key == digest(body), "Request changed")
        group = key
        variant = None
        if state == "pending" and body["scope"].startswith("probe-"):
            spec = next(iter(body["services"].values()))
            variant = spec["command"][2:]
            spec["command"] = spec["command"][:2]
            group = digest(body)
        item = result.setdefault(
            group,
            dict(id=key, status=state, body=body, pins=json.loads(pins), members=[], variants=[]),
        )
        item["members"].append(key)
        if variant is not None:
            item["variants"].append(variant)
    return list(result.values())


def present(db, item):
    body = item["body"]
    status = item["status"]
    clean = json.loads(summary(body))
    refs = ", ".join(body.get("images", []))
    title = body["scope"] + " " + refs
    if item["variants"]:
        clean = {"arguments": json.loads(summary(item["variants"])), **clean}
        title += f" ({len(item['variants'])} variants)"
    details = {"digests": item["pins"], **clean}
    artifacts = dict(db.execute("SELECT service,image FROM artifacts WHERE id=?", (item["id"],)))
    if artifacts:
        details["artifacts"] = artifacts
    if status == "pending":
        old = db.execute(
            "SELECT body,pins FROM requests WHERE scope=? AND status='approved' ORDER BY stamp DESC LIMIT 1",
            (body["scope"],),
        ).fetchone()
        if old:
            prior = {"digests": json.loads(old[1]), **json.loads(summary(json.loads(old[0])))}
            details["changes"] = list(
                difflib.unified_diff(
                    json.dumps(prior, indent=2).splitlines(),
                    json.dumps(details, indent=2).splitlines(),
                    "approved",
                    "requested",
                    lineterm="",
                )
            )
    return dict(
        id=item["id"],
        title=title,
        status=status if status in ("approved", "pending") else "denied",
        version=digest([item["members"], status, item["pins"]]),
        details=details,
    )


def review(client, req):
    action = req["action"]
    with journal() as db:
        items = groups(db)
        if action == "list":
            return [present(db, x) for x in items]
        key = lookup(db, req["id"])[0]
        item = next(x for x in items if key in x["members"])
        current = present(db, item)
        if "version" in req:
            require(req["version"] == current["version"], "Selection changed. Refresh and retry.")
        if action == "inspect":
            return current
        if action == "review":
            if item["status"] != "pending" or item["pins"]:
                return current
        else:
            require(req.get("version") == current["version"], "Review first")
            state = {
                "approve": "approved",
                "reject": "rejected",
                "revoke": "revoked",
                "restore": "pending",
            }[action]
            if action == "approve":
                require(
                    set(item["pins"]) == set(item["body"]["images"]), "Review image digests first"
                )
            for member in item["members"]:
                if action == "restore":
                    require(current["status"] == "denied")
                    db.execute(
                        "UPDATE requests SET status='pending',pins='{}' WHERE id=?", (member,)
                    )
                    record(db, "restored", member)
                else:
                    decide(db, member, state, item["pins"])
    if action == "review":
        pins = {ref: pin(client.api, ref) for ref in item["body"]["images"]}
        with journal() as db:
            fresh = next((x for x in groups(db) if key in x["members"]), None)
            require(
                fresh and present(db, fresh)["version"] == current["version"],
                "Selection changed. Review again.",
            )
            fresh["pins"] = pins
            for member in fresh["members"]:
                db.execute("UPDATE requests SET pins=? WHERE id=?", (canonical(pins), member))
            return present(db, fresh)
    if state == "revoked":
        for member in item["members"]:
            for container in client.containers.list(
                all=True, filters={"label": "local.sandbox.request=" + member}
            ):
                container.remove(force=True, v=True)
    return {"result": state}


def admin(client, action, key):
    if action == "review-json":
        print(json.dumps(review(client, json.load(sys.stdin))))
        return
    if action == "audit":
        with journal() as db:
            for row in db.execute("SELECT * FROM events ORDER BY rowid DESC LIMIT 200"):
                print(*row)
        return
    if action in ("approvals", "policies"):
        for row in review(client, {"action": "list"}):
            if row["status"] == ("approved" if action == "policies" else "pending"):
                print(row["id"], row["title"])
        return
    mode = "inspect" if action in ("reject", "revoke") else "review"
    row = review(client, {"action": mode, "id": key})
    print(row["id"], row["status"])
    print(json.dumps(row["details"], indent=2))
    if action == "approval-show":
        return
    confirmation = action.upper() + " " + row["id"][:12]
    require(input(f"Type {confirmation} to confirm: ") == confirmation, "Cancelled")
    print(review(client, dict(action=action, id=row["id"], version=row["version"]))["result"])


if __name__ == "__main__":
    import docker

    try:
        admin(docker.from_env(), sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
    except (ValueError, KeyError, EOFError) as exc:
        sys.exit(str(exc))

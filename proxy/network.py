"""Private, offline domain decisions. Only the operator can invoke the CLI."""

import contextlib
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import time

if __package__:
    from . import rules
else:
    import rules

DATABASE = "/network/access.db"


def domain(host):
    import tldextract

    if not hasattr(domain, "parser"):
        domain.parser = tldextract.TLDExtract(
            cache_dir=None, suffix_list_urls=(), include_psl_private_domains=True
        )
    parsed = domain.parser(rules.hostname(host))
    if not parsed.suffix or not parsed.domain:
        raise ValueError("A registrable public domain is required")
    return parsed.top_domain_under_public_suffix


@contextlib.contextmanager
def database():
    with contextlib.closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS domains(
          name TEXT PRIMARY KEY,status TEXT,revision TEXT,first INTEGER,last INTEGER,
          attempts INTEGER,hosts TEXT)""")
        db.execute("CREATE TABLE IF NOT EXISTS events(stamp INTEGER,name TEXT,action TEXT)")
        db.execute("BEGIN IMMEDIATE")
        yield db


def access(host):
    name = domain(host)
    now = int(time.time())
    with database() as db:
        row = db.execute(
            "SELECT status,revision,hosts FROM domains WHERE name=?", (name,)
        ).fetchone()
        if row and row[0] == "approved":
            return name, row[1]
        if not row:
            if (
                db.execute("SELECT count(*) FROM domains WHERE status='pending'").fetchone()[0]
                >= 1000
            ):
                return None
            db.execute(
                "INSERT INTO domains VALUES(?,?,?,?,?,?,?)",
                (name, "pending", secrets.token_hex(16), now, now, 1, json.dumps([host])),
            )
        else:
            hosts = json.loads(row[2])
            if host not in hosts and len(hosts) < 32:
                hosts.append(host)
            db.execute(
                "UPDATE domains SET last=?,attempts=attempts+1,hosts=? WHERE name=?",
                (now, json.dumps(hosts), name),
            )
    return None


def active():
    with database() as db:
        return set(db.execute("SELECT name,revision FROM domains WHERE status='approved'"))


def bootstrap_domains():
    # A previous decision is inactive when the entire domain is now a default.
    path = Path("/config/domains.txt")
    if not path.is_file():
        return set()
    entries = set(path.read_text().splitlines())
    return {name for name in entries if "*." + name in entries}


def handle(req):
    with database() as db:
        if req["action"] == "audit":
            return list(db.execute("SELECT * FROM events ORDER BY rowid DESC LIMIT 200"))
        if req["action"] == "list":
            defaults = bootstrap_domains()
            return [
                dict(
                    id=name,
                    title=name,
                    status=status,
                    version=rev,
                    details={
                        "coverage": "HTTPS 443, all paths and subdomains",
                        "attempts": count,
                        "first UTC": time.strftime("%F %T", time.gmtime(first)),
                        "last UTC": time.strftime("%F %T", time.gmtime(last)),
                        "hosts": json.loads(hosts),
                    },
                )
                for name, status, rev, first, last, count, hosts in db.execute(
                    "SELECT * FROM domains ORDER BY first,name"
                )
                if name not in defaults
            ]
        action = req["action"]
        name = req["id"]
        if domain(name) != name:
            raise ValueError("Use the registrable domain")
        before, after = {
            "approve": ("pending", "approved"),
            "reject": ("pending", "denied"),
            "revoke": ("approved", "denied"),
            "restore": ("denied", "pending"),
        }[action]
        if not db.execute(
            "UPDATE domains SET status=?,revision=? WHERE name=? AND status=? AND revision=?",
            (after, secrets.token_hex(16), name, before, req["version"]),
        ).rowcount:
            raise ValueError("Decision changed. Refresh and retry.")
        db.execute("INSERT INTO events VALUES(?,?,?)", (int(time.time()), name, action))
        db.execute("DELETE FROM events WHERE rowid <= (SELECT max(rowid) FROM events)-200")
        return {"result": after}


if __name__ == "__main__":
    try:
        print(json.dumps(handle(json.load(sys.stdin))))
    except (ValueError, KeyError) as exc:
        sys.exit(str(exc))

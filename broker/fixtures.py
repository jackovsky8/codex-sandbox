"""Write-only, bounded chunk store for reviewed fixtures and staged build contexts."""

import base64
import hashlib
import re

if __package__:
    from . import approvals as store
else:
    import approvals as store

CHUNK = 1024**2
FILE = 16 * CHUNK
TOTAL = 64 * CHUNK
BUILD = 256 * CHUNK


def put(data):
    store.require(set(data) == {"sha256", "data"} and re.fullmatch("[a-f0-9]{64}", data["sha256"]))
    value = base64.b64decode(data["data"], validate=True)
    store.require(
        0 < len(value) <= CHUNK and hashlib.sha256(value).hexdigest() == data["sha256"],
        "Invalid fixture chunk",
    )
    root = store.ROOT / "chunks"
    root.mkdir(exist_ok=True, mode=0o700)
    path = root / data["sha256"]
    if path.exists():
        return
    entries = list(root.iterdir())
    store.require(
        len(entries) < 10000 and sum(p.stat().st_size for p in entries) + len(value) <= 512 * CHUNK,
        "Fixture store full",
    )
    tmp = root / "partial"
    tmp.write_bytes(value)
    tmp.replace(path)


def verified_chunks(ref, limit=FILE):
    store.require(
        set(ref) == {"chunks", "size", "sha256"}
        and type(ref["size"]) == int
        and 0 <= ref["size"] <= limit
    )
    chunks = ref["chunks"]
    store.require(isinstance(chunks, list) and len(chunks) == (ref["size"] + CHUNK - 1) // CHUNK)
    digest = hashlib.sha256()
    remaining = ref["size"]
    for key in chunks:
        store.require(re.fullmatch("[a-f0-9]{64}", key))
        value = (store.ROOT / "chunks" / key).read_bytes()
        store.require(
            len(value) == min(CHUNK, remaining) and hashlib.sha256(value).hexdigest() == key
        )
        digest.update(value)
        remaining -= len(value)
        yield value
    store.require(digest.hexdigest() == ref["sha256"], "Snapshot digest mismatch")


def read(ref):
    return b"".join(verified_chunks(ref))


def safe(path):
    parts = path.lower().split("/")
    return not any(
        x.startswith(".")
        or x
        in {
            "node_modules",
            "target",
            "build",
            "dist",
            "secrets",
            "credentials",
            "auth.json",
            "id_rsa",
            "id_ed25519",
            "settings.xml",
            "test-results",
            "playwright-report",
        }
        or x.endswith((".key", ".pem", ".p12", ".keyring", ".jks", ".pfx", ".kdbx"))
        for x in parts
    )

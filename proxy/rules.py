"""Shared validation for administrator input and runtime lookups."""

import json
from pathlib import Path
import re

RULES = Path("/rules")
FORBIDDEN = {
    "host",
    "connection",
    "content-length",
    "transfer-encoding",
    "upgrade",
    "trailer",
    "te",
    "expect",
    "keep-alive",
    "forwarded",
    "via",
    "cookie",
    "set-cookie",
    "content-encoding",
    "content-type",
    "range",
    "origin",
    "referer",
    "user-agent",
    "accept",
    "accept-encoding",
    "location",
    "www-authenticate",
    "max-forwards",
}


def hostname(value):
    host = value.lower()
    if not re.fullmatch(
        r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]",
        host,
    ):
        raise ValueError("Enter an exact DNS hostname")
    return host


def validate(header, value):
    if (
        not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9-]{0,126}", header)
        or header.lower() in FORBIDDEN
        or header.lower().startswith(("proxy-", "x-forwarded-", "sec-"))
    ):
        raise ValueError("Invalid or reserved header")
    if not re.fullmatch(r"[!-~][ -~]{0,4095}", value) or value.endswith(" "):
        raise ValueError("Use a nonempty printable ASCII value without surrounding spaces")
    return header, value


def load(host):
    if hostname(host) in GITHUB:
        return ("Authorization", None) if github() else None
    path = RULES / (hostname(host) + ".json")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if not (RULES / "ready").is_file():
            raise ValueError("Rules unavailable")
        return None
    data = json.loads(raw)
    return validate(data["header"], data["value"])


GITHUB = ("github.com", "api.github.com")


def repository(value):
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}", value)
        or value.split("/")[1] in (".", "..")
        or value.lower().endswith(".git")
    ):
        raise ValueError("Expected OWNER/REPO")
    return value.lower()


def selection(record):
    token = record["token"]
    repos = record["repositories"]
    if (
        not re.fullmatch(r"github_pat_[A-Za-z0-9_]{1,512}", token)
        or not isinstance(repos, list)
        or not 1 <= len(repos) <= 100
    ):
        raise ValueError("Invalid GitHub selection")
    return token, sorted({repository(repo) for repo in repos})


def github():
    try:
        return selection(json.loads((RULES / "github-access").read_bytes()))
    except FileNotFoundError:
        if not (RULES / "ready").is_file():
            raise ValueError("Rules unavailable")
        return None


def github_header(host, method, target):
    import base64

    token, repos = github()
    path, _, query = target.partition(b"?")
    if host == "github.com":
        match = re.fullmatch(
            rb"/([^/]+/[^/]+?)(?:\.git)?/(info/refs|git-upload-pack|git-receive-pack)", path
        )
        if not match or not (
            (
                method == b"GET"
                and match[2] == b"info/refs"
                and query in (b"service=git-upload-pack", b"service=git-receive-pack")
            )
            or (method == b"POST" and match[2] != b"info/refs" and not query)
        ):
            return None
        value = "Basic " + base64.b64encode(("x-access-token:" + token).encode()).decode()
    elif host == "api.github.com":
        match = re.fullmatch(rb"/repos/([^/]+/[^/]+)(/.*)?", path)
        if not match or not (
            (
                method in (b"GET", b"HEAD")
                and re.fullmatch(rb"(?:/[a-zA-Z0-9_-]+)*", match[2] or b"")
            )
            or (
                method == b"POST"
                and not query
                and re.fullmatch(rb"/(?:pulls|issues(?:/[1-9][0-9]*/comments)?)", match[2] or b"")
            )
            or (
                method == b"PATCH"
                and not query
                and re.fullmatch(rb"/issues/[1-9][0-9]*", match[2] or b"")
            )
        ):
            return None
        value = "Bearer " + token
    else:
        return None
    try:
        repo = repository(match[1].decode("ascii"))
    except ValueError:
        return None
    return value if repo in repos else None

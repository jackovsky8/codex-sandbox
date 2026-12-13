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
    path = RULES / (hostname(host) + ".json")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if not (RULES / "ready").is_file():
            raise ValueError("Rules unavailable")
        return None
    data = json.loads(raw)
    return validate(data["header"], data["value"])

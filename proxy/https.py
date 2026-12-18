"""Single HTTP/1.1 exchange per authenticated CONNECT, with strict origin binding."""

import http.client
import json
import socket
import ssl
import h11

if __package__:
    from . import rules
else:
    import rules

HOP = {
    b"connection",
    b"keep-alive",
    b"proxy-connection",
    b"proxy-authorization",
    b"proxy-authenticate",
    b"te",
    b"trailer",
    b"upgrade",
}


def event(conn, stream):
    while True:
        item = conn.next_event()
        if item is h11.NEED_DATA:
            conn.receive_data(stream.recv(65536))
        elif item is h11.PAUSED or isinstance(item, h11.ConnectionClosed):
            raise ValueError("Unexpected end of message")
        else:
            return item


def clean(headers):
    dropped = set(HOP)
    for k, v in headers:
        if k == b"connection":
            for token in v.lower().split(b","):
                if token.strip() not in (b"close", b"keep-alive"):
                    raise ValueError("Unsupported connection")
    names = {k for k, _ in headers}
    if (
        {b"transfer-encoding", b"content-length"} <= names
        or b"upgrade" in names
        or b"trailer" in names
    ):
        raise ValueError("Ambiguous framing")
    return [(k, v) for k, v in headers if k not in dropped]


def forward_body(src, inp, dst, out):
    while True:
        item = event(src, inp)
        if isinstance(item, h11.EndOfMessage):
            if item.headers:
                raise ValueError("Trailers disabled")
            out.sendall(dst.send(item))
            return
        if not isinstance(item, h11.Data):
            raise ValueError("Invalid body")
        out.sendall(dst.send(item))


def receive_body(conn, client):
    data = bytearray()
    while True:
        item = event(conn, client)
        if isinstance(item, h11.EndOfMessage) and not item.headers:
            return bytes(data)
        if not isinstance(item, h11.Data) or len(data) + len(item.data) > 512 * 1024:
            raise ValueError("Invalid or oversized request")
        data.extend(item.data)


def forbidden(conn, client, message, drain=False):
    if drain and not conn.they_are_waiting_for_100_continue:
        try:
            receive_body(conn, client)
        except (ValueError, h11.RemoteProtocolError, OSError):
            pass
    body = json.dumps({"message": "Sandbox proxy: " + message}).encode()
    client.sendall(
        conn.send(
            h11.Response(
                status_code=403,
                reason=b"Forbidden",
                headers=[
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            )
        )
        + conn.send(h11.Data(data=body))
        + conn.send(h11.EndOfMessage())
    )


def ordinary_issue(peer, target, value):
    # GitHub also accepts pull request numbers on issue routes. Check with
    # trusted headers over a new TLS connection to the already vetted peer.
    with socket.create_connection(peer.getpeername()[:2], timeout=10) as raw:
        with upstream_context().wrap_socket(raw, server_hostname="api.github.com") as sock:
            sock.sendall(
                b"GET "
                + target
                + b" HTTP/1.1\r\nHost: api.github.com\r\nUser-Agent: sandbox-proxy\r\nAuthorization: "
                + value.encode()
                + b"\r\nConnection: close\r\n\r\n"
            )
            with http.client.HTTPResponse(sock) as response:
                response.begin()
                if response.status != 200:
                    return False
                item = json.loads(response.read(1024 * 1024))
                return (
                    isinstance(item, dict)
                    and item.get("number") == int(target.rsplit(b"/", 1)[1])
                    and "pull_request" not in item
                )


def issue_payload(req, raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or not data:
        raise ValueError
    if req.target.endswith(b"/comments"):
        allowed = {"body"}
    elif req.method == b"PATCH":
        allowed = {"body", "labels", "state"}
    else:
        allowed = {"title", "body", "labels"}
        if not data.get("title"):
            raise ValueError
    if data.keys() - allowed or data.get("state", "open") not in ("open", "closed"):
        raise ValueError
    for name, val in data.items():
        if name == "labels":
            if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                raise ValueError
        elif not isinstance(val, str):
            raise ValueError
    return json.dumps(data).encode()


def exchange(client, peer, host):
    downstream = h11.Connection(h11.SERVER)
    upstream = h11.Connection(h11.CLIENT)
    req = event(downstream, client)
    if (
        not isinstance(req, h11.Request)
        or req.method in (b"CONNECT", b"TRACE")
        or req.http_version != b"1.1"
    ):
        raise ValueError("Invalid request")
    names = [v.lower() for k, v in req.headers if k == b"host"]
    if (
        names not in ([host.encode()], [(host + ":443").encode()])
        or not req.target.startswith(b"/")
        or req.target.startswith(b"//")
    ):
        raise ValueError("Origin mismatch")
    header, value = rules.load(host)
    key = header.lower().encode()
    headers = [(k, v) for k, v in clean(req.headers) if k not in (key, b"expect")]
    if host in rules.GITHUB:
        value = rules.github_header(host, req.method, req.target)
        headers = [
            (k, v)
            for k, v in headers
            if k
            not in (
                b"x-http-method-override",
                b"x-method-override",
                b"x-original-url",
                b"x-rewrite-url",
            )
        ]
        if (
            not value
            and req.method not in (b"GET", b"HEAD")
            and not (
                host == "github.com"
                and req.method == b"POST"
                and req.target.endswith(b"/git-upload-pack")
            )
        ):
            return forbidden(
                downstream,
                client,
                "GitHub write blocked. Check the selected repository, HTTP method and REST route.",
                drain=True,
            )
    payload = None
    if (
        host == "api.github.com"
        and req.method in (b"PATCH", b"POST")
        and not req.target.endswith(b"/pulls")
    ):
        if downstream.they_are_waiting_for_100_continue:
            client.sendall(downstream.send(h11.InformationalResponse(status_code=100, headers=[])))
        try:
            payload = issue_payload(req, receive_body(downstream, client))
        except (ValueError, RecursionError):
            return forbidden(downstream, client, "Invalid or unsupported GitHub issue fields.")
        if req.method == b"PATCH":
            try:
                verified = ordinary_issue(peer, req.target, value)
            except (OSError, http.client.HTTPException, ValueError, RecursionError):
                verified = False
            if not verified:
                return forbidden(
                    downstream,
                    client,
                    "Cannot verify an ordinary issue. Pull request edits are blocked.",
                )
        headers = [
            (k, v)
            for k, v in headers
            if k
            not in (b"content-type", b"content-length", b"content-encoding", b"transfer-encoding")
        ]
        headers.extend(
            [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
            ]
        )
    if value:
        headers.append((key, value.encode()))
    headers.append((b"connection", b"close"))
    peer.sendall(upstream.send(h11.Request(method=req.method, target=req.target, headers=headers)))
    if downstream.they_are_waiting_for_100_continue:
        client.sendall(downstream.send(h11.InformationalResponse(status_code=100, headers=[])))
    if payload is None:
        forward_body(downstream, client, upstream, peer)
    else:
        peer.sendall(upstream.send(h11.Data(data=payload)) + upstream.send(h11.EndOfMessage()))
    response = event(upstream, peer)
    while isinstance(response, h11.InformationalResponse) and response.status_code != 101:
        response = event(upstream, peer)
    if not isinstance(response, h11.Response):
        raise ValueError("Unexpected response")
    headers = [(k, v) for k, v in clean(response.headers) if k != key]
    for k, v in headers:
        if k == b"location" and 300 <= response.status_code < 400:
            # Never follow redirects. Allow only unambiguous same-origin paths.
            if not v.startswith(b"/") or v.startswith(b"//") or b"\\" in v:
                client.sendall(
                    downstream.send(
                        h11.Response(
                            status_code=403,
                            headers=[(b"content-length", b"0"), (b"connection", b"close")],
                        )
                    )
                )
                return
    headers.append((b"connection", b"close"))
    client.sendall(
        downstream.send(
            h11.Response(status_code=response.status_code, reason=response.reason, headers=headers)
        )
    )
    forward_body(upstream, peer, downstream, client)


def upstream_context():
    return ssl.create_default_context()


def intercept(handler, peer, host):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(rules.RULES / (host + ".pem"))
    context.set_alpn_protocols(["http/1.1"])

    def check_name(sock, sni, ctx):
        if not sni or sni.lower() != host:
            return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME

    context.sni_callback = check_name
    upstream = upstream_context()
    upstream.set_alpn_protocols(["http/1.1"])
    with upstream.wrap_socket(peer, server_hostname=host) as remote:
        handler.established()
        with context.wrap_socket(handler.connection, server_side=True) as client:
            client.settimeout(30)
            exchange(client, remote, host)

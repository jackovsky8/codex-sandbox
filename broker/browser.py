"""One session per broker relay. The other end is a fixed worker over pinned SSH."""

import json
import os
from pathlib import Path
import secrets
import selectors
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

ENDPOINT = Path("/tmp/browser-endpoint")


def endpoint():
    if not ENDPOINT.is_file():
        raise ValueError("No available browser worker")
    return json.loads(ENDPOINT.read_text())


def relay():
    import docker

    from contextlib import closing

    with closing(docker.from_env()) as client:
        nets = client.containers.get(os.environ["HOSTNAME"]).attrs["NetworkSettings"]["Networks"]
        address = nets["codex-sandbox_control"]["IPAddress"]
    token = secrets.token_hex(32)

    class Probe(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/" + token:
                return self.send_error(404)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"sandbox-browser-probe")

    with socket.socket() as listener, HTTPServer((address, 0), Probe) as service:
        listener.bind((address, 0))
        listener.listen(1)
        tmp = ENDPOINT.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {"port": listener.getsockname()[1], "probe": service.server_port, "token": token}
            )
        )
        tmp.replace(ENDPOINT)
        with selectors.DefaultSelector() as sel:
            sel.register(listener, selectors.EVENT_READ)
            sel.register(0, selectors.EVENT_READ)
            if any(k.fd == 0 for k, _ in sel.select()):
                return
        conn, _ = listener.accept()
        ENDPOINT.unlink(missing_ok=True)
        with conn:
            conn.settimeout(10)
            line = conn.makefile("rb", buffering=0).readline(128)
            if line != f"GET /{token} HTTP/1.1\r\n".encode():
                return
            threading.Thread(target=service.serve_forever, daemon=True).start()
            print("START", flush=True)
            if sys.stdin.buffer.readline(16) != b"READY\n":
                return
            sys.stdout.buffer.write(b"GET /sandbox HTTP/1.1\r\n")
            sys.stdout.buffer.flush()
            with selectors.DefaultSelector() as sel:
                sel.register(conn, selectors.EVENT_READ)
                sel.register(0, selectors.EVENT_READ)
                deadline = time.monotonic() + 3600
                while time.monotonic() < deadline:
                    events = sel.select(300)
                    if not events:
                        break
                    for k, _ in events:
                        data = os.read(k.fd, 65536)
                        if not data:
                            return
                        if k.fd == 0:
                            conn.sendall(data)
                        else:
                            sys.stdout.buffer.write(data)
                            sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        relay()
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        ENDPOINT.unlink(missing_ok=True)

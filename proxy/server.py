import ipaddress, re, select, socket, socketserver, threading
from http.server import BaseHTTPRequestHandler

with open("/config/domains.txt") as f:
    DOMAINS = [x.strip().lower() for x in f if x.strip() and not x.startswith("#")]
LIMIT = threading.BoundedSemaphore(32)


def allowed(host):
    return any(host == d or (d.startswith("*.") and host.endswith(d[1:])) for d in DOMAINS)


def public(address):
    ip = ipaddress.ip_address(address)
    return ip.version == 4 and ip.is_global and not ip.is_multicast and not ip.is_reserved


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def do_CONNECT(self):
        match = re.fullmatch(r"([a-zA-Z0-9.-]+):443", self.path)
        if not match or not allowed(match[1].lower()):
            return self.send_error(403)
        if not LIMIT.acquire(False):
            return self.send_error(503)
        peer = None
        try:
            addresses = socket.getaddrinfo(match[1], 443, socket.AF_INET, socket.SOCK_STREAM)
            if not addresses or any(not public(a[4][0]) for a in addresses):
                return self.send_error(403)
            for a in addresses:
                try:
                    peer = socket.socket(a[0], a[1], a[2])
                    peer.settimeout(10)
                    peer.connect(a[4])
                    break
                except OSError:
                    if peer:
                        peer.close()
                    peer = None
            if peer is None:
                return self.send_error(502)
            self.send_response(200, "Connection established")
            self.end_headers()
            self.wfile.flush()
            self.connection.settimeout(30)
            peer.settimeout(30)
            while True:
                readable, _, _ = select.select([self.connection, peer], [], [], 300)
                if not readable:
                    break
                for src in readable:
                    data = src.recv(65536)
                    if not data:
                        return
                    (peer if src is self.connection else self.connection).sendall(data)
        except OSError:
            pass
        finally:
            if peer:
                peer.close()
            LIMIT.release()

    def do_GET(self):
        self.send_error(403)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    Server(("0.0.0.0", 3128), Handler).serve_forever()

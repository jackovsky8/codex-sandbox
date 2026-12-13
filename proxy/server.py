import ipaddress, re, select, socket, socketserver, threading
from http.server import BaseHTTPRequestHandler

if __package__:
    from . import https, rules, network
else:
    import https, rules, network

DOMAINS = []


def resolve(host):
    addresses = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
    return addresses if addresses and all(public(a[4][0]) for a in addresses) else []


LIMIT = threading.BoundedSemaphore(32)


TUNNELS = {}
GUARD = threading.Lock()


def disconnect_revoked():
    with GUARD:
        if not TUNNELS:
            return
        try:
            live = network.active()
        except Exception:
            live = set()
        for conn, token in TUNNELS.items():
            if token not in live:
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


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

    def established(self):
        self.send_response(200, "Connection established")
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True

    def do_CONNECT(self):
        match = re.fullmatch(r"([a-zA-Z0-9.-]+):443", self.path)
        if not match or self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length"):
            return self.send_error(403)
        try:
            host = rules.hostname(match[1])
            authenticate = rules.load(host) is not None
        except (ValueError, TypeError, KeyError, OSError):
            return self.send_error(403)
        try:
            token = None if allowed(host) else network.access(host)
            if not token and not allowed(host):
                return self.send_error(403)
        except ValueError:
            return self.send_error(403)
        except Exception:
            return self.send_error(503)
        if not LIMIT.acquire(False):
            return self.send_error(503)
        peer = None
        watched = None
        try:
            if token:
                with GUARD:
                    watched = self.connection.dup()
                    TUNNELS[watched] = token
                if token not in network.active():
                    return self.send_error(403)
            try:
                addresses = resolve(host)
            except socket.gaierror:
                return self.send_error(502, "DNS resolution failed for upstream IPv4 address")
            if not addresses:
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
            if authenticate:
                try:
                    https.intercept(self, peer, host)
                except Exception:
                    # No headers, TLS details or payloads in logs or errors.
                    self.close_connection = True
                return
            self.established()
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
            if watched:
                with GUARD:
                    TUNNELS.pop(watched, None)
                watched.close()
            LIMIT.release()

    def do_GET(self):
        self.send_error(403)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def service_actions(self):
        disconnect_revoked()


if __name__ == "__main__":
    with open("/config/domains.txt") as f:
        DOMAINS = [x.strip().lower() for x in f if x.strip() and not x.startswith("#")]
    Server(("0.0.0.0", 3128), Handler).serve_forever()

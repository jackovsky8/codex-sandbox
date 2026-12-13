"""Private, ephemeral TLS origins. No credentials or external endpoints required."""

import base64
import contextlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from proxy import rules


class ValidationTests(unittest.TestCase):
    def test_exact_hostname(self):
        self.assertEqual(rules.hostname("API.Example.COM"), "api.example.com")
        for host in (
            "*.example.com",
            "example.com/path",
            "example.com:443",
            "example.com.",
            "127.0.0.1",
            "user@example.com",
            "../config",
        ):
            with self.assertRaises(ValueError):
                rules.hostname(host)

    def test_header_validation(self):
        rules.validate("X-Api-Key", "demo")
        for key in (
            "Proxy-Authorization",
            "X-Forwarded-Host",
            "HoSt",
            "Transfer-Encoding",
            "Content-Length",
            "X:Bad",
            "Connection",
            "Bad Header",
        ):
            with self.assertRaises(ValueError):
                rules.validate(key, "demo")
        for value in ("", " foo", "foo\r\nX: test", "x\0y", "x" * 4097):
            with self.assertRaises(ValueError):
                rules.validate("Authorization", value)


class Origin(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append((self.headers.get_all("X-Test-Key"), self.path))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "https://other.example.com/")
        else:
            self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


@unittest.skipUnless(
    importlib.util.find_spec("h11")
    and importlib.util.find_spec("cryptography")
    and shutil.which("keytool")
    and Path("/etc/ssl/certs/java/cacerts").is_file(),
    "Requires h11, cryptography and Java trust store",
)
class IntegrationTests(unittest.TestCase):
    host = "test.example.com"

    def setUp(self):
        from proxy import server, https, admin

        self.admin = admin
        self.server = server
        self.https = https
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module, attr, sub in [
            (rules, "RULES", "rules"),
            (admin, "CA", "signer"),
            (admin, "TRUST", "public"),
        ]:
            path = self.root / sub
            path.mkdir()
            self.use(patch.object(module, attr, path))
        admin.initialize()
        # Isolate access authorization from the credential lifecycle.
        self.use(
            patch.object(
                server.network,
                "access",
                side_effect=lambda h: ("example.com", "test")
                if h == self.host and rules.load(h)
                else None,
            )
        )
        self.use(patch.object(server.network, "active", return_value={("example.com", "test")}))
        self.enroll("initial")
        self.client = ssl.create_default_context(cafile=str(admin.TRUST / "proxy.crt"))
        origin = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        origin.requests = []
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(rules.RULES / (self.host + ".pem"))
        origin.socket = ctx.wrap_socket(origin.socket, server_side=True)
        self.origin = origin
        self.proxy = server.Server(("127.0.0.1", 0), server.Handler)
        for point in (origin, self.proxy):
            threading.Thread(target=point.serve_forever, args=(0.05,), daemon=True).start()
            self.addCleanup(point.server_close)
            self.addCleanup(point.shutdown)
        self.use(
            patch.object(
                server,
                "resolve",
                return_value=socket.getaddrinfo(
                    *origin.server_address, socket.AF_INET, socket.SOCK_STREAM
                ),
            )
        )
        self.use(
            patch.object(
                https,
                "upstream_context",
                side_effect=lambda: ssl.create_default_context(
                    cafile=str(admin.TRUST / "proxy.crt")
                ),
            )
        )

    def use(self, mock):
        mock.start()
        self.addCleanup(mock.stop)

    def enroll(self, value):
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", side_effect=[self.host, "X-Test-Key"]),
            patch("getpass.getpass", return_value=value),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.admin.main("add")

    def get(self, path="/", host=None, tunnel=None):
        conn = http.client.HTTPSConnection(
            *self.proxy.server_address, context=self.client, timeout=5
        )
        conn.set_tunnel(tunnel or self.host, 443)
        with contextlib.closing(conn):
            conn.request(
                "GET", path, headers={"Host": host or self.host, "x-test-key": "untrusted"}
            )
            response = conn.getresponse()
            response.read()
            return response.status

    def test_lifecycle(self):
        self.assertEqual(self.get("/one"), 200)
        self.enroll("rotated")
        self.assertEqual(self.get("/two?q=1"), 200)
        self.assertEqual(self.origin.requests, [(["initial"], "/one"), (["rotated"], "/two?q=1")])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.admin.main("list")
        self.assertEqual(output.getvalue().strip(), self.host + " X-Test-Key")
        self.assertEqual(self.get("/redirect"), 403)
        with self.assertRaises(OSError):
            self.get(host="other.example.com")
        with self.assertRaises(OSError):
            self.get(tunnel="sub." + self.host)
        with (
            patch.object(self.https, "upstream_context", side_effect=ssl.create_default_context),
            self.assertRaises(OSError),
        ):
            self.get()
        self.assertEqual(len(self.origin.requests), 3)
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value=self.host),
            contextlib.redirect_stdout(output),
        ):
            self.admin.main("remove")
        with self.assertRaises(OSError):
            self.get()
        with patch.object(self.server, "DOMAINS", [self.host]):
            self.assertEqual(self.get(), 200)
            self.assertEqual(self.origin.requests[-1], (["untrusted"], "/"))

    def test_github_enrollment(self):
        token = "github_" + "pat_example"
        output = io.StringIO()
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("getpass.getpass", side_effect=["classic", token]),
            contextlib.redirect_stdout(output),
        ):
            with self.assertRaises(ValueError):
                self.admin.main("github")
            self.assertIsNone(rules.load("github.com"))
            self.admin.main("github")
            self.admin.main("list")
        basic = base64.b64encode(("x-access-token:" + token).encode()).decode()
        self.assertEqual(rules.load("api.github.com"), ("Authorization", "Bearer " + token))
        self.assertEqual(rules.load("github.com"), ("Authorization", "Basic " + basic))
        self.assertIsNone(rules.load("other.github.com"))
        self.assertNotIn(token, output.getvalue())
        self.assertNotIn(basic, output.getvalue())

    def test_clients(self):
        base = "https://" + self.host
        host, port = self.proxy.server_address
        proxy = f"http://{host}:{port}"
        trust = self.admin.TRUST
        env = dict(
            os.environ,
            https_proxy=proxy,
            HTTPS_PROXY=proxy,
            NO_PROXY="",
            no_proxy="",
            CURL_CA_BUNDLE=str(trust / "bundle.pem"),
            SSL_CERT_FILE=str(trust / "bundle.pem"),
            NODE_USE_ENV_PROXY="1",
            NODE_EXTRA_CA_CERTS=str(trust / "proxy.crt"),
        )

        def run(*cmd):
            result = subprocess.run(cmd, env=env, capture_output=True, timeout=25)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertEqual(result.stdout.strip(), b"ok")
            self.assertEqual(self.origin.requests[-1][0], ["initial"])

        run("curl", "-fsS", base + "/curl")
        if shutil.which("node") and b"--use-env-proxy" in subprocess.check_output(
            ["node", "--help"]
        ):
            run("node", "-e", f"fetch('{base}/node').then(r=>r.text()).then(console.log)")
        if shutil.which("javac"):
            source = self.root / "Probe.java"
            source.write_text(
                "class Probe { public static void main(String[] args) throws Exception {System.out.write(new java.net.URL(args[0]).openStream().readAllBytes());System.out.flush();}}"
            )
            run(
                "java",
                f"-Dhttps.proxyHost={host}",
                f"-Dhttps.proxyPort={port}",
                f"-Djavax.net.ssl.trustStore={trust}/cacerts",
                str(source),
                base + "/java",
            )

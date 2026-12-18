"""Private, ephemeral TLS origins. No credentials or external endpoints required."""

import base64
import contextlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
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
    def handle(self):
        # Negative origin tests deliberately close the TLS tunnel before a request.
        with contextlib.suppress(ConnectionResetError):
            super().handle()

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

        def enroll(value):
            record = {"token": value, "repositories": ["Owner/Project"]}
            with patch("sys.stdin", io.StringIO(json.dumps(record))):
                self.admin.main("github")

        with contextlib.redirect_stdout(output):
            with self.assertRaises(ValueError):
                enroll("classic")
            self.assertIsNone(rules.load("github.com"))
            enroll(token)
            self.admin.main("github-list")
            self.admin.initialize()
        self.assertIn("owner/project", output.getvalue())
        self.assertTrue((self.admin.TRUST / "github-enabled").exists())
        basic = base64.b64encode(("x-access-token:" + token).encode()).decode()
        header = rules.github_header
        self.assertEqual(
            header("api.github.com", b"POST", b"/repos/OWNER/project/pulls"), "Bearer " + token
        )
        self.assertEqual(
            header("github.com", b"POST", b"/owner/project.git/git-receive-pack"), "Basic " + basic
        )
        self.assertEqual(
            header("github.com", b"GET", b"/owner/project.git/info/refs?service=git-upload-pack"),
            "Basic " + basic,
        )
        for target in (
            b"/graphql",
            b"/repos/owner/project2/pulls",
            b"/repos/owner/project/../other",
            b"/repos/owner/project/%2e%2e",
            b"/repos/owner/project%2fother",
            b"/user",
        ):
            for method in (b"GET", b"POST"):
                self.assertIsNone(header("api.github.com", method, target))
        self.assertIsNone(header("github.com", b"POST", b"/owner/other.git/git-receive-pack"))
        self.assertIsNone(rules.load("other.github.com"))
        with contextlib.redirect_stdout(output):
            self.admin.main("github-remove")
        self.assertIsNone(rules.load("github.com"))
        self.assertFalse((self.admin.TRUST / "github-enabled").exists())
        self.assertNotIn(token, output.getvalue())
        self.assertNotIn(basic, output.getvalue())

    def test_github_exchange(self):
        from unittest.mock import MagicMock

        token = "github_" + "pat_synthetic"
        record = {"token": token, "repositories": ["demo/a"]}
        with patch("sys.stdin", io.StringIO(json.dumps(record))):
            self.admin.main("github")
        for method, path, expected in (
            ("GET", "/repos/demo/a", 200),
            ("GET", "/repos/demo/b", 200),
            ("POST", "/repos/demo/b/pulls", 403),
            ("POST", "/graphql", 403),
            ("POST", "/repos/demo/a/pulls", 200),
        ):
            client, peer = MagicMock(), MagicMock()
            client.recv.return_value = (
                f"{method} {path} HTTP/1.1\r\nHost: api.github.com\r\nAuthorization: user-value\r\nContent-Length: 0\r\n\r\n"
            ).encode()
            peer.recv.return_value = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
            self.https.exchange(client, peer, "api.github.com")
            sent = b"".join(call.args[0] for call in peer.sendall.call_args_list)
            received = b"".join(call.args[0] for call in client.sendall.call_args_list)
            self.assertIn(f"HTTP/1.1 {expected}".encode(), received)
            self.assertNotIn(token.encode(), received)
            self.assertNotIn(b"user-value", sent)
            self.assertEqual(token.encode() in sent, path.startswith("/repos/demo/a"))
            if expected == 403:
                self.assertFalse(sent)

    def test_issue_writes(self):
        from unittest.mock import MagicMock

        token = "github_" + "pat_synthetic"
        with patch(
            "sys.stdin", io.StringIO(json.dumps({"token": token, "repositories": ["demo/a"]}))
        ):
            self.admin.main("github")
        for method, path, data, ordinary, allowed in (
            ("POST", "a/issues", {"title": "Test", "body": "Details"}, True, True),
            ("POST", "a/issues/12/comments", {"body": "Text"}, False, True),
            (
                "PATCH",
                "a/issues/12",
                {"state": "closed", "labels": ["bug"], "body": "fix"},
                True,
                True,
            ),
            ("PATCH", "a/issues/12", {"state": "open"}, True, True),
            ("PATCH", "a/issues/12", {"state": "closed"}, False, False),
            ("PATCH", "a/issues/12", {"assignees": ["demo"]}, True, False),
            ("POST", "b/issues", {"title": "Test"}, True, False),
            ("POST", "a/issues?override=1", {"title": "Test"}, True, False),
            ("DELETE", "a/issues/12", {}, True, False),
            ("PUT", "a/pulls/12/merge", {}, True, False),
        ):
            with self.subTest(path=path, method=method):
                client, peer = MagicMock(), MagicMock()
                raw = json.dumps(data).encode()
                client.recv.side_effect = [
                    f"{method} /repos/demo/{path} HTTP/1.1\r\nHost: api.github.com\r\nContent-Length: {len(raw)}\r\n\r\n".encode(),
                    raw,
                ]
                peer.recv.return_value = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
                with patch.object(self.https, "ordinary_issue", return_value=ordinary):
                    self.https.exchange(client, peer, "api.github.com")
                result = b"".join(c.args[0] for c in client.sendall.call_args_list)
                self.assertNotIn(token.encode(), result)
                if allowed:
                    sent = b"".join(c.args[0] for c in peer.sendall.call_args_list)
                    self.assertIn(token.encode(), sent)
                    self.assertEqual(json.loads(sent.split(b"\r\n\r\n", 1)[1]), data)
                else:
                    peer.sendall.assert_not_called()
                    self.assertIn(b"403 Forbidden", result)
                    self.assertIn(b"Sandbox proxy", result)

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

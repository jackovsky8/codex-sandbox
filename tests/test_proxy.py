import importlib.util
import ast, pathlib, unittest, ipaddress


class ProxyPolicyTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((pathlib.Path(__file__).parents[1] / "proxy/server.py").read_text())
        tree.body = [
            x
            for x in tree.body
            if isinstance(x, ast.FunctionDef) and x.name in ("allowed", "public")
        ]
        self.ns = {"ipaddress": ipaddress, "DOMAINS": ["api.openai.com", "*.chatgpt.com"]}
        exec(compile(tree, "proxy", "exec"), self.ns)

    def test_domain(self):
        f = self.ns["allowed"]
        self.assertTrue(f("api.openai.com"))
        self.assertTrue(f("a.chatgpt.com"))
        self.assertFalse(f("evilchatgpt.com"))
        self.assertFalse(f("api.openai.com.example.com"))

    def test_file_delivery_defaults(self):
        path = pathlib.Path(__file__).parents[1] / "config/domains.txt"
        self.ns["DOMAINS"] = path.read_text().splitlines()
        allowed = self.ns["allowed"]
        self.assertTrue(allowed("oaiusercontent.com"))
        self.assertTrue(allowed("files.oaiusercontent.com"))
        self.assertTrue(allowed("a.b.oaiusercontent.com"))
        self.assertFalse(allowed("eviloaiusercontent.com"))
        self.assertFalse(allowed("oaiusercontent.com.example.org"))
        self.assertFalse(allowed("github.com"))

    def test_ip(self):
        f = self.ns["public"]
        self.assertTrue(f("1.1.1.1"))
        for ip in [
            "127.0.0.1",
            "10.1.1.1",
            "192.168.1.1",
            "169.254.169.254",
            "100.64.0.1",
            "224.1.1.1",
            "::1",
        ]:
            self.assertFalse(f(ip), ip)

    @unittest.skipUnless(importlib.util.find_spec("h11"), "Requires h11")
    def test_dns_failure_returns_bad_gateway(self):
        import socket
        from unittest.mock import MagicMock, patch
        from proxy import server

        handler = MagicMock(path="test.example.com:443", headers={})
        with (
            patch.object(server, "DOMAINS", ["test.example.com"]),
            patch.object(server.rules, "load", return_value=("Authorization", "dummy")),
            patch.object(server, "resolve", side_effect=socket.gaierror()),
            patch.object(server.https, "intercept") as intercept,
        ):
            server.Handler.do_CONNECT(handler)
            handler.send_error.assert_called_once_with(
                502, "DNS resolution failed for upstream IPv4 address"
            )
            intercept.assert_not_called()

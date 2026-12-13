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

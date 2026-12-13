import io
import unittest
from unittest.mock import patch, MagicMock

# Exercise the real HTTP parser without a Docker daemon or SDK.
with patch.dict(
    "sys.modules", {"docker": MagicMock(), "docker.errors": MagicMock(NotFound=LookupError)}
):
    from broker import server


class BrokerTests(unittest.TestCase):
    @patch.dict(server.POLICIES, {"postgres": {}})
    def test_request_policy(self):
        cases = [
            ("GET /services", "", 200),
            ("POST /containers/create", "", 404),
            ("DELETE /containers/postgres/logs", "", 405),
            ("POST /containers/postgres?bind=/", "", 404),
            ("POST /containers/postgres", "Content-Length: 1", 400),
            ("POST /containers/postgres", "Content-Length: 0\r\nContent-Length: 1", 400),
            ("POST /containers/postgres", "Transfer-Encoding: chunked", 400),
        ]
        with patch.object(server, "client") as client:
            for request, headers, status in cases:
                with self.subTest(request=request, headers=headers):
                    sock = MagicMock()
                    raw = f"{request} HTTP/1.1\r\n{headers}\r\n\r\n"
                    sock.makefile.return_value = io.BytesIO(raw.encode())
                    server.Handler(sock, ("127.0.0.1", 1234), None)
                    response = sock.sendall.call_args_list[0].args[0]
                    self.assertEqual(int(response.split()[1]), status)
            client.assert_not_called()

    def test_ownership(self):
        with self.assertRaises(RuntimeError):
            server.owned(MagicMock(), "postgres")

    def test_invalid_digest(self):
        with (
            patch("builtins.open"),
            patch.object(
                server.json, "load", return_value=dict.fromkeys(server.POLICIES, "redis:latest")
            ),
        ):
            with self.assertRaises(RuntimeError):
                server.catalog()

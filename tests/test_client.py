import http.server
import threading
import unittest

from opsgenie_export.client import REGIONS, Client, OpsgenieError, urllib_transport

from fake import FakeApi, status

KEY = "11111111-2222-3333-4444-555555555555"


def client(api: FakeApi, **kw) -> tuple[Client, list[float]]:
    sleeps: list[float] = []
    return Client(api_key=KEY, base_url=api.host, transport=api, sleep=sleeps.append, **kw), sleeps


class ClientTest(unittest.TestCase):
    def test_sends_geniekey_and_query(self):
        api = FakeApi({r"/v2/teams": {"data": []}})
        c, _ = client(api)
        self.assertEqual(c.get("/v2/teams", {"expand": "x"}), {"data": []})
        path, query, headers = api.calls[0]
        self.assertEqual((path, query), ("/v2/teams", {"expand": "x"}))
        self.assertEqual(headers["Authorization"], f"GenieKey {KEY}")

    def test_eu_region_host(self):
        api = FakeApi({r"/v2/teams": {"data": []}}, host=REGIONS["eu"])
        c, _ = client(api)
        c.get("/v2/teams")
        self.assertEqual(REGIONS["eu"], "https://api.eu.opsgenie.com")

    def test_retries_429_with_documented_backoff(self):
        throttled = status(429, {"x-ratelimit-state": "THROTTLED", "x-ratelimit-period-in-sec": "1"})
        api = FakeApi({r"/v2/teams": [throttled, throttled, status(503), {"data": [{"id": "t"}]}]})
        c, sleeps = client(api)
        self.assertEqual(c.get("/v2/teams")["data"], [{"id": "t"}])
        self.assertEqual(len(api.calls), 4)
        # 2^attempt x 200 ms (+ up to 25 % jitter)
        for attempt, slept in enumerate(sleeps, 1):
            self.assertGreaterEqual(slept, 0.2 * 2**attempt)
            self.assertLessEqual(slept, 0.25 * 2**attempt)

    def test_gives_up_after_max_retries(self):
        api = FakeApi({r"/v2/teams": [status(429)]})
        c, sleeps = client(api, max_retries=3)
        with self.assertRaises(OpsgenieError) as ctx:
            c.get("/v2/teams")
        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(len(api.calls), 4)
        self.assertIn("rate limiting", str(ctx.exception))

    def test_backoff_is_capped(self):
        api = FakeApi({r"/v2/teams": [status(500)]})
        c, sleeps = client(api, max_retries=10)
        with self.assertRaises(OpsgenieError):
            c.get("/v2/teams")
        self.assertLessEqual(max(sleeps), 30 * 1.25)

    def test_401_and_403_explain_what_to_do_and_hide_the_key(self):
        for code, words in ((401, "--region eu"), (403, "Configuration Access")):
            api = FakeApi({r"/v2/users": status(code)})
            c, _ = client(api)
            with self.assertRaises(OpsgenieError) as ctx:
                c.get("/v2/users")
            self.assertEqual(ctx.exception.status, code)
            self.assertIn(words, str(ctx.exception))
            self.assertNotIn(KEY, str(ctx.exception))
            self.assertEqual(len(api.calls), 1, "client errors are not retried")

    def test_connection_errors_are_retried(self):
        calls = []

        def flaky(url, headers, timeout):
            calls.append(url)
            raise ConnectionResetError("boom")

        c = Client(api_key=KEY, transport=flaky, sleep=lambda _s: None, max_retries=2)
        with self.assertRaises(OpsgenieError) as ctx:
            c.get("/v2/teams")
        self.assertEqual(len(calls), 3)
        self.assertIn("Could not reach", str(ctx.exception))

    def test_rejects_deeply_nested_json(self):
        from opsgenie_export.client import Response

        api = FakeApi({r"/v2/teams": Response(200, {}, b"[" * 200_000 + b"]" * 200_000)})
        c, _ = client(api)
        with self.assertRaises(OpsgenieError):
            c.get("/v2/teams")

    def test_rejects_non_json(self):
        from opsgenie_export.client import Response

        api = FakeApi({r"/v2/teams": Response(200, {}, b"<html>")})
        c, _ = client(api)
        with self.assertRaises(OpsgenieError):
            c.get("/v2/teams")


class _Handler(http.server.BaseHTTPRequestHandler):
    seen: list[tuple[str, str]] = []

    def do_GET(self):  # noqa: N802
        _Handler.seen.append((self.path, self.headers.get("Authorization", "")))
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.end_headers()
            return
        body = b'{"data": [{"id": "t1"}], "took": 0}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class UrllibTransportTest(unittest.TestCase):
    """The real HTTP transport against a local server."""

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_get(self):
        c = Client(api_key=KEY, base_url=self.base, transport=urllib_transport)
        self.assertEqual(c.get("/v2/teams")["data"], [{"id": "t1"}])
        self.assertIn(("/v2/teams", f"GenieKey {KEY}"), _Handler.seen)

    def test_does_not_follow_redirects(self):
        c = Client(api_key=KEY, base_url=self.base, transport=urllib_transport)
        with self.assertRaises(OpsgenieError) as ctx:
            c.get("/redirect")
        self.assertEqual(ctx.exception.status, 302)
        self.assertIn("not followed", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

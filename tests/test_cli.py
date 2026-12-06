import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

import yaml

from opsgenie_export.cli import main

from fake import FakeApi, doc_account, status

KEY = "11111111-2222-3333-4444-555555555555"


class Tty(io.StringIO):
    def isatty(self):
        return False


def cli(args, routes=None, env=None):
    api = FakeApi(routes or doc_account())
    out, err = io.StringIO(), io.StringIO()
    code = main(args, env={"OPSGENIE_API_KEY": KEY} if env is None else env, transport=api, stdin=Tty(), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue(), api


class CliTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "opsgenie-export.yaml"

    def test_writes_private_yaml(self):
        code, _, err, _ = cli(["-o", str(self.path)])
        self.assertEqual(code, 0, err)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        text = self.path.read_text()
        self.assertTrue(text.startswith("# Opsgenie configuration exported by opsgenie-export."))
        doc = yaml.safe_load(text)
        self.assertEqual(list(doc), ["export", "users", "teams", "schedules", "escalations", "integrations", "heartbeats"])
        self.assertEqual(doc["users"][0]["username"], "john.doe@opsgenie.com")
        self.assertNotIn(KEY, text)
        self.assertNotIn("&id", text)  # no YAML anchors
        self.assertIn("Exported 2 users, 3 teams", err)

    def test_json_by_extension(self):
        path = Path(self.dir.name) / "out.json"
        code, _, _, _ = cli(["-o", str(path), "-q"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(path.read_text())["export"]["counts"]["teams"], 3)

    def test_stdout(self):
        code, out, err, _ = cli(["-o", "-", "--format", "json", "-q"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(json.loads(out)["export"]["format"], "opsgenie-export")

    def test_refuses_to_overwrite(self):
        self.path.write_text("keep me")
        code, _, err, api = cli(["-o", str(self.path)])
        self.assertEqual(code, 1)
        self.assertIn("--force", err)
        self.assertEqual(self.path.read_text(), "keep me")
        self.assertEqual(api.calls, [], "nothing is read before the output is known to be writable")
        code, _, _, _ = cli(["-o", str(self.path), "--force", "-q"])
        self.assertEqual(code, 0)

    def test_key_from_file(self):
        keyfile = Path(self.dir.name) / "key"
        keyfile.write_text(KEY + "\n")
        code, _, _, api = cli(["-o", str(self.path), "--api-key-file", str(keyfile), "-q"], env={})
        self.assertEqual(code, 0)
        self.assertEqual(api.calls[0][2]["Authorization"], f"GenieKey {KEY}")

    def test_no_key(self):
        code, _, err, api = cli(["-o", str(self.path)], env={})
        self.assertEqual(code, 1)
        self.assertIn("no API key", err)
        self.assertEqual(api.calls, [])

    def test_fatal_error_writes_nothing(self):
        routes = doc_account()
        routes[r"/v2/users"] = status(401)
        code, _, err, _ = cli(["-o", str(self.path)], routes=routes)
        self.assertEqual(code, 1)
        self.assertIn("--region eu", err)
        self.assertIn("Nothing was written", err)
        self.assertFalse(self.path.exists())

    def test_incomplete_export_exits_2(self):
        routes = doc_account()
        routes[r"/v2/heartbeats"] = status(403)
        code, _, err, _ = cli(["-o", str(self.path)], routes=routes)
        self.assertEqual(code, 2)
        self.assertIn("Incomplete", err)
        self.assertFalse(yaml.safe_load(self.path.read_text())["export"]["complete"])

    def test_malformed_key_is_refused_before_any_request(self):
        for bad in ("x", KEY + "\r\nX-Injected: 1", "has space inside key"):
            code, _, err, api = cli(["-o", str(self.path)], env={"OPSGENIE_API_KEY": bad})
            self.assertEqual(code, 1, bad)
            self.assertIn("does not look like", err)
            self.assertEqual(api.calls, [])
            self.assertNotIn(bad, err)

    def test_names_from_the_api_cannot_drive_the_terminal(self):
        routes = doc_account()
        routes[r"/v2/teams"] = {"data": [{"id": "t1", "name": "evil\x1b]0;pwned\x07\x1b[2J"}]}
        routes[r"/v2/teams/[^/]+"] = {"data": {"id": "t1", "name": "evil", "members": []}}
        code, _, err, _ = cli(["-o", str(self.path)], routes=routes)
        self.assertEqual(code, 0)
        self.assertNotIn("\x1b", err)
        self.assertIn("evil?]0;pwned??[2J", err)

    def test_key_echoed_by_opsgenie_is_scrubbed(self):
        routes = doc_account()
        routes[r"/v2/heartbeats"] = {"data": {"heartbeats": [{"name": "hb", "description": f"uses {KEY}"}]}}
        code, _, _, _ = cli(["-o", str(self.path), "-q"], routes=routes)
        self.assertEqual(code, 0)
        self.assertNotIn(KEY, self.path.read_text())


if __name__ == "__main__":
    unittest.main()

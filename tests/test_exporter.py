import copy
import datetime as dt
import unittest

from opsgenie_export.client import Client, OpsgenieError
from opsgenie_export.exporter import Exporter

from fake import FakeApi, doc_account, fixture, status

KEY = "11111111-2222-3333-4444-555555555555"
NOW = dt.datetime(2026, 12, 6, 12, 0, tzinfo=dt.timezone.utc)


def run(routes, skip=()):
    api = FakeApi(routes)
    client = Client(api_key=KEY, base_url=api.host, transport=api, sleep=lambda _s: None)
    return Exporter(client, skip=skip).run(NOW), api


class DocAccountTest(unittest.TestCase):
    """A whole export from the example responses in Opsgenie's API documentation."""

    @classmethod
    def setUpClass(cls):
        cls.doc, cls.api = run(doc_account())

    def test_metadata(self):
        meta = self.doc["export"]
        self.assertEqual(meta["format"], "opsgenie-export")
        self.assertEqual(meta["version"], 1)
        self.assertEqual(meta["exportedAt"], "2026-12-06T12:00:00Z")
        self.assertEqual(meta["api"], "https://api.opsgenie.com")
        self.assertTrue(meta["complete"], meta["warnings"])
        self.assertEqual(meta["counts"], {"users": 2, "teams": 3, "schedules": 1, "escalations": 2, "integrations": 7, "heartbeats": 3})

    def test_users_are_detailed_with_contacts_and_notification_rules(self):
        users = self.doc["users"]
        self.assertEqual([u["username"] for u in users], ["john.doe@opsgenie.com", "jane.doe@opsgenie.com"])
        john = users[0]
        self.assertEqual(john["userContacts"][0]["contactMethod"], "email")
        self.assertEqual(john["skypeUsername"], "doejohn")
        self.assertEqual(len(john["notificationRules"]), 7)
        rule = john["notificationRules"][0]
        self.assertEqual(rule["actionType"], "create-alert")
        self.assertIn("steps", rule)  # from Get Notification Rule, not only the list
        self.assertIn(("/v2/users/b5b92115-bfe7-43eb-8c2a-e467f2e5ddc4", {"expand": "contact"}), [(p, q) for p, q, _ in self.api.calls])

    def test_teams_have_members_and_routing_rules(self):
        ops = self.doc["teams"][0]
        self.assertEqual(ops["name"], "ops_team")
        self.assertEqual([m["role"] for m in ops["members"]], ["admin", "user", "user"])
        self.assertEqual(len(ops["routingRules"]), 3)
        self.assertTrue(ops["routingRules"][2]["isDefault"])

    def test_schedules_have_full_rotations_and_overrides(self):
        schedule = self.doc["schedules"][0]
        self.assertEqual(schedule["id"], "d875e654-9b4e-4219-alp3-0c26936d18de")
        rotation = schedule["rotations"][0]
        self.assertEqual(rotation["timeRestriction"]["type"], "time-of-day")
        self.assertEqual(rotation["endDate"], "2017-02-23T06:00:00Z")
        self.assertEqual([o["alias"] for o in schedule["overrides"]], ["OverrideAlias", "OverrideAlias2"])
        self.assertIn(("/v2/schedules", {"expand": "rotation"}), [(p, q) for p, q, _ in self.api.calls])

    def test_escalations_from_the_list(self):
        esc = self.doc["escalations"][1]
        self.assertEqual(esc["name"], "ops_team_escalation")
        self.assertEqual([r["notifyType"] for r in esc["rules"]], ["default", "next", "all"])
        self.assertEqual(self.doc["escalations"][0]["repeat"]["count"], 13)
        self.assertNotIn("/v2/escalations/4e8de428-f403-4e82-b46a-4402b8e7a5ed", self.api.paths())

    def test_integrations_merge_list_and_detail(self):
        zenoss = next(i for i in self.doc["integrations"] if i["name"] == "Zenoss")
        self.assertEqual(zenoss["teamId"], "87311c02-edda-11eb-9a03-0242ac130003")  # only in the list
        self.assertTrue(zenoss["allowReadAccess"])  # only in Get Integration

    def test_heartbeats(self):
        self.assertEqual([h["name"] for h in self.doc["heartbeats"]], ["hb1", "hb2", "hb3"])

    def test_only_get_requests_to_the_api_host(self):
        self.assertTrue(all(p.startswith("/v2/") for p in self.api.paths()))


class PaginationTest(unittest.TestCase):
    def users_routes(self, total, reported_total=None, evil_next=True):
        template = fixture("users-list")["data"][0]
        everyone = []
        for i in range(total):
            u = copy.deepcopy(template)
            u.update({"id": f"u{i:04}", "username": f"user{i:04}@example.com"})
            everyone.append(u)

        def users(_path, query):
            offset, limit = int(query["offset"]), int(query["limit"])
            page = everyone[offset:offset + limit]
            body = {"totalCount": reported_total if reported_total is not None else total, "data": page, "took": 0.1, "requestId": "r"}
            if offset + limit < total and evil_next:
                # Opsgenie's documented paging links are plain http; they must never be followed.
                body["paging"] = {"next": f"http://evil.example/v2/users?offset={offset + limit}"}
            return body

        routes = doc_account()
        routes[r"/v2/users"] = users
        routes[r"/v2/users/[^/]+"] = lambda path, _q: {"data": next(u for u in everyone if u["id"] == path.rsplit("/", 1)[1])}
        return routes

    def test_walks_offsets_and_never_follows_paging_urls(self):
        doc, api = run(self.users_routes(250), skip=["notification-rules"])
        self.assertEqual(len(doc["users"]), 250)
        pages = [q for p, q, _ in api.calls if p == "/v2/users"]
        self.assertEqual([q["offset"] for q in pages], ["0", "100", "200"])
        self.assertTrue(all(q["limit"] == "100" and q["sort"] == "username" and q["order"] == "asc" for q in pages))
        self.assertTrue(doc["export"]["complete"])

    def test_exact_multiple_of_page_size_stops(self):
        doc, api = run(self.users_routes(200, evil_next=False), skip=["notification-rules"])
        self.assertEqual(len(doc["users"]), 200)
        self.assertEqual(len([1 for p in api.paths() if p == "/v2/users"]), 2)

    def test_total_count_mismatch_is_a_warning(self):
        doc, _ = run(self.users_routes(5, reported_total=6), skip=["notification-rules"])
        self.assertFalse(doc["export"]["complete"])
        self.assertIn("reported 6 users but 5", doc["export"]["warnings"][0])

    def test_unexpected_paging_on_an_unpaged_list_is_a_warning(self):
        routes = doc_account()
        teams = fixture("teams-list")
        teams["paging"] = {"next": "https://api.opsgenie.com/v2/teams?offset=3"}
        routes[r"/v2/teams"] = teams
        doc, _ = run(routes)
        self.assertIn("documents as unpaged", " ".join(doc["export"]["warnings"]))


class FailureTest(unittest.TestCase):
    def test_user_gone_midway_keeps_the_summary(self):
        routes = doc_account()
        routes[r"/v2/users/[^/]+"] = status(404)
        doc, _ = run(routes, skip=["notification-rules"])
        self.assertEqual(doc["users"][0]["username"], "john.doe@opsgenie.com")
        self.assertNotIn("userContacts", doc["users"][0])
        self.assertFalse(doc["export"]["complete"])

    def test_forbidden_optional_parts_become_warnings(self):
        routes = doc_account()
        routes[r"/v2/integrations"] = status(403)
        routes[r"/v2/heartbeats"] = status(403)
        doc, _ = run(routes)
        self.assertEqual(doc["integrations"], [])
        self.assertEqual(doc["heartbeats"], [])
        self.assertEqual(len(doc["export"]["warnings"]), 2)

    def test_forbidden_core_part_is_fatal(self):
        routes = doc_account()
        routes[r"/v2/users"] = status(403)
        with self.assertRaises(OpsgenieError):
            run(routes)

    def test_skip(self):
        doc, api = run(doc_account(), skip=["notification-rules", "routing-rules", "integrations", "heartbeats"])
        self.assertNotIn("integrations", doc)
        self.assertNotIn("heartbeats", doc)
        self.assertNotIn("notificationRules", doc["users"][0])
        self.assertNotIn("routingRules", doc["teams"][0])
        self.assertFalse(any("notification-rules" in p or "routing-rules" in p or "integrations" in p for p in api.paths()))


class RedactionTest(unittest.TestCase):
    def test_integration_secrets_are_redacted(self):
        routes = doc_account()
        original = routes[r"/v2/integrations/[^/]+"]

        def with_secrets(path, query):
            body = original(path, query)
            body["data"]["apiKey"] = "deadbeef-secret"
            body["data"]["settings"] = {"authToken": "t0ken", "url": "https://example.com", "tokenEnabled": True}
            return body

        routes[r"/v2/integrations/[^/]+"] = with_secrets
        doc, _ = run(routes)
        first = doc["integrations"][0]
        self.assertEqual(first["apiKey"], "[redacted]")
        self.assertEqual(first["settings"], {"authToken": "[redacted]", "url": "https://example.com", "tokenEnabled": True})
        self.assertEqual(doc["export"]["redactedSecrets"], 14)


if __name__ == "__main__":
    unittest.main()

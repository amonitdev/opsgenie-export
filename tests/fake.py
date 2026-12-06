"""A fake Opsgenie API serving recorded example responses from Opsgenie's documentation."""

from __future__ import annotations

import copy
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Mapping

from opsgenie_export.client import Response

FIXTURES = Path(__file__).parent / "fixtures" / "docs"


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


Handler = Callable[[str, dict[str, str]], Any]  # (path, query) -> body dict | Response


class FakeApi:
    def __init__(self, routes: Mapping[str, Any] | None = None, host: str = "https://api.opsgenie.com"):
        self.host = host
        self.routes: dict[str, Any] = dict(routes or {})
        self.calls: list[tuple[str, dict[str, str], dict[str, str]]] = []  # (path, query, headers)

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> Response:
        parsed = urllib.parse.urlsplit(url)
        assert f"{parsed.scheme}://{parsed.netloc}" == self.host, f"request to unexpected host: {url}"
        query = dict(urllib.parse.parse_qsl(parsed.query))
        path = urllib.parse.unquote(parsed.path)
        self.calls.append((path, query, dict(headers)))
        for pattern, answer in self.routes.items():
            if re.fullmatch(pattern, path):
                if callable(answer):
                    answer = answer(path, query)
                if isinstance(answer, list):  # a sequence of answers, one per call
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                if isinstance(answer, Response):
                    return answer
                return Response(200, {"content-type": "application/json"}, json.dumps(answer).encode())
        return Response(404, {}, json.dumps({"message": "Not found", "took": 0}).encode())

    def paths(self) -> list[str]:
        return [p for p, _q, _h in self.calls]


def doc_account() -> dict[str, Any]:
    """Routes for a whole account built from the documentation's examples."""
    users_page = fixture("users-list")
    users_page.pop("paging")  # one page holding everything
    users_page["totalCount"] = len(users_page["data"])

    def user_get(path: str, _q: dict[str, str]) -> dict[str, Any]:
        uid = path.rsplit("/", 1)[1]
        body = fixture("user-get")
        listed = next(u for u in users_page["data"] if u["id"] == uid)
        body["data"].update({"id": uid, "username": listed["username"], "fullName": listed["fullName"]})
        return body

    def rule_get(path: str, _q: dict[str, str]) -> dict[str, Any]:
        rid = path.rsplit("/", 1)[1]
        body = fixture("notification-rule-get")
        listed = next(r for r in fixture("notification-rules-list")["data"] if r["id"] == rid)
        body["data"].update(listed)
        return body

    def team_get(path: str, _q: dict[str, str]) -> dict[str, Any]:
        tid = path.rsplit("/", 1)[1]
        body = fixture("team-get")
        listed = next(t for t in fixture("teams-list")["data"] if t["id"] == tid)
        body["data"].update(listed)
        return body

    def schedule_get(path: str, _q: dict[str, str]) -> dict[str, Any]:
        sid = path.rsplit("/", 1)[1]
        body = fixture("schedule-get")
        body["data"]["id"] = sid
        return body

    def integration_get(path: str, _q: dict[str, str]) -> dict[str, Any]:
        iid = path.rsplit("/", 1)[1]
        body = fixture("integration-get")
        listed = next(i for i in fixture("integrations-list")["data"] if i["id"] == iid)
        body["data"].update({"name": listed["name"], "type": listed["type"], "enabled": listed["enabled"]})
        return body

    return {
        r"/v2/users": lambda _p, _q: copy.deepcopy(users_page),
        r"/v2/users/[^/]+/notification-rules": lambda _p, _q: fixture("notification-rules-list"),
        r"/v2/users/[^/]+/notification-rules/[^/]+": rule_get,
        r"/v2/users/[^/]+": user_get,
        r"/v2/teams": lambda _p, _q: fixture("teams-list"),
        r"/v2/teams/[^/]+/routing-rules": lambda _p, _q: fixture("team-routing-rules-list"),
        r"/v2/teams/[^/]+": team_get,
        r"/v2/schedules": lambda _p, _q: fixture("schedules-list"),
        r"/v2/schedules/[^/]+/overrides": lambda _p, _q: fixture("schedule-overrides-list"),
        r"/v2/schedules/[^/]+": schedule_get,
        r"/v2/escalations": lambda _p, _q: fixture("escalations-list"),
        r"/v2/integrations": lambda _p, _q: fixture("integrations-list"),
        r"/v2/integrations/[^/]+": integration_get,
        r"/v2/heartbeats": lambda _p, _q: fixture("heartbeats-list"),
    }


def status(code: int, headers: Mapping[str, str] | None = None, body: Any = None) -> Response:
    return Response(code, dict(headers or {}), json.dumps(body if body is not None else {"message": "error"}).encode())

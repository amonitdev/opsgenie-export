"""Read an Opsgenie account's configuration into one plain document.

Every exported object is the ``data`` object exactly as Opsgenie's API returns it
(field names and values untouched), so any tool that knows the Opsgenie API can read
the file. The exporter adds only these keys to them:

- ``users[].notificationRules``  - the user's notification rules (Get Notification Rule each)
- ``teams[].routingRules``       - the team's routing rules
- ``schedules[].overrides``      - the schedule's overrides

and a top-level ``export`` block with metadata, counts and warnings.
"""

from __future__ import annotations

import datetime as _dt
import urllib.parse
from typing import Any, Callable, Iterable

from . import __version__
from .client import Client, OpsgenieError
from .redact import redact_secrets

PAGE_SIZE = 100
MAX_PAGES = 10_000

SECTIONS = ("users", "teams", "schedules", "escalations", "integrations", "heartbeats")
OPTIONAL = ("notification-rules", "routing-rules", "integrations", "heartbeats")

FORMAT = "opsgenie-export"
FORMAT_VERSION = 1

Progress = Callable[[str], None]


def _q(identifier: Any) -> str:
    return urllib.parse.quote(str(identifier), safe="")


def _list(body: dict[str, Any]) -> list[dict[str, Any]]:
    data = body.get("data")
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def _one(body: dict[str, Any]) -> dict[str, Any] | None:
    data = body.get("data")
    return data if isinstance(data, dict) else None


class Exporter:
    def __init__(self, client: Client, skip: Iterable[str] = (), progress: Progress | None = None):
        self.client = client
        self.skip = set(skip)
        self.progress = progress or (lambda _msg: None)
        self.warnings: list[str] = []

    # -- helpers -----------------------------------------------------------------------

    def _warn(self, message: str) -> None:
        self.warnings.append(message)
        self.progress(f"warning: {message}")

    def _unpaged(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """A list that Opsgenie documents as returned whole. Say so if it ever pages."""
        body = self.client.get(path, params)
        paging = body.get("paging")
        if isinstance(paging, dict) and paging.get("next"):
            self._warn(f"{path} returned a next page, which Opsgenie documents as unpaged; only the first page was exported.")
        return body

    def _optional(self, label: str, fn: Callable[[], Any], default: Any) -> Any:
        """Run ``fn``; a 403/404 becomes a warning, since some plans or keys lack a domain."""
        try:
            return fn()
        except OpsgenieError as err:
            if err.status in (403, 404):
                self._warn(f"{label}: {err}")
                return default
            raise

    def _detail(self, label: str, path: str, fallback: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Get one object in full; if it vanished meanwhile, keep what the list said."""
        try:
            detail = _one(self.client.get(path, params))
        except OpsgenieError as err:
            if err.status in (403, 404):
                self._warn(f"{label}: {err} Kept the summary from the list.")
                return dict(fallback)
            raise
        if detail is None:
            self._warn(f"{label}: Opsgenie returned no data. Kept the summary from the list.")
            return dict(fallback)
        # The list sometimes carries fields the detail lacks (e.g. an integration's teamId).
        return {**fallback, **detail}

    # -- sections ----------------------------------------------------------------------

    def users(self) -> list[dict[str, Any]]:
        self.progress("users: listing")
        users: list[dict[str, Any]] = []
        seen: set[str] = set()
        total: int | None = None
        offset = 0
        for _ in range(MAX_PAGES):
            # Sort explicitly so offsets walk one stable order.
            body = self.client.get("/v2/users", {"limit": PAGE_SIZE, "offset": offset, "sort": "username", "order": "asc"})
            page = _list(body)
            if isinstance(body.get("totalCount"), int):
                total = body["totalCount"]
            for user in page:
                key = str(user.get("id"))
                if key not in seen:
                    seen.add(key)
                    users.append(user)
            offset += PAGE_SIZE
            paging = body.get("paging") if isinstance(body.get("paging"), dict) else {}
            more = bool(paging.get("next")) or (total is not None and offset < total)
            # Never follow paging["next"] itself: we only trust our own host and offsets.
            if not page or not more:
                break
        else:
            self._warn(f"users: stopped after {MAX_PAGES} pages.")
        if total is not None and len(users) != total:
            self._warn(f"users: Opsgenie reported {total} users but {len(users)} were read (users changed during the export?).")

        detailed = []
        for i, user in enumerate(users, 1):
            self.progress(f"users: {i}/{len(users)} {user.get('username', user.get('id'))}")
            full = self._detail(f"user {user.get('username', user.get('id'))}", f"/v2/users/{_q(user.get('id'))}", user, {"expand": "contact"})
            if "notification-rules" not in self.skip:
                full["notificationRules"] = self._optional(
                    f"notification rules of {user.get('username', user.get('id'))}",
                    lambda u=user: self._notification_rules(u),
                    [],
                )
            detailed.append(full)
        return detailed

    def _notification_rules(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        base = f"/v2/users/{_q(user.get('id'))}/notification-rules"
        rules = _list(self._unpaged(base))
        return [self._detail(f"notification rule {rule.get('name', rule.get('id'))} of {user.get('username')}", f"{base}/{_q(rule.get('id'))}", rule) for rule in rules]

    def teams(self) -> list[dict[str, Any]]:
        self.progress("teams: listing")
        teams = _list(self._unpaged("/v2/teams"))
        out = []
        for i, team in enumerate(teams, 1):
            self.progress(f"teams: {i}/{len(teams)} {team.get('name')}")
            full = self._detail(f"team {team.get('name')}", f"/v2/teams/{_q(team.get('id'))}", team)
            if "routing-rules" not in self.skip:
                full["routingRules"] = self._optional(
                    f"routing rules of team {team.get('name')}",
                    lambda t=team: _list(self._unpaged(f"/v2/teams/{_q(t.get('id'))}/routing-rules")),
                    [],
                )
            out.append(full)
        return out

    def schedules(self) -> list[dict[str, Any]]:
        self.progress("schedules: listing")
        schedules = _list(self._unpaged("/v2/schedules", {"expand": "rotation"}))
        out = []
        for i, schedule in enumerate(schedules, 1):
            self.progress(f"schedules: {i}/{len(schedules)} {schedule.get('name')}")
            # The list leaves out rotation details such as endDate and timeRestriction.
            full = self._detail(f"schedule {schedule.get('name')}", f"/v2/schedules/{_q(schedule.get('id'))}", schedule)
            full["overrides"] = _list(self._unpaged(f"/v2/schedules/{_q(schedule.get('id'))}/overrides"))
            out.append(full)
        return out

    def escalations(self) -> list[dict[str, Any]]:
        self.progress("escalations: listing")
        # The list already carries rules and repeat in full.
        return _list(self._unpaged("/v2/escalations"))

    def integrations(self) -> list[dict[str, Any]]:
        self.progress("integrations: listing")
        integrations = _list(self._unpaged("/v2/integrations"))
        out = []
        for i, integration in enumerate(integrations, 1):
            self.progress(f"integrations: {i}/{len(integrations)} {integration.get('name')}")
            out.append(self._detail(f"integration {integration.get('name')}", f"/v2/integrations/{_q(integration.get('id'))}", integration))
        return out

    def heartbeats(self) -> list[dict[str, Any]]:
        self.progress("heartbeats: listing")
        data = self._unpaged("/v2/heartbeats").get("data")
        beats = data.get("heartbeats") if isinstance(data, dict) else None
        return [b for b in beats if isinstance(b, dict)] if isinstance(beats, list) else []

    # -- all ---------------------------------------------------------------------------

    def run(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        now = now or _dt.datetime.now(_dt.timezone.utc)
        sections: dict[str, Any] = {
            "users": self.users(),
            "teams": self.teams(),
            "schedules": self.schedules(),
            "escalations": self.escalations(),
        }
        if "integrations" not in self.skip:
            sections["integrations"] = self._optional("integrations", self.integrations, [])
        if "heartbeats" not in self.skip:
            sections["heartbeats"] = self._optional("heartbeats", self.heartbeats, [])

        redacted = redact_secrets(sections.get("integrations", []))
        if redacted:
            self.progress(f"integrations: redacted {redacted} secret value(s)")

        return {
            "export": {
                "format": FORMAT,
                "version": FORMAT_VERSION,
                "tool": f"opsgenie-export {__version__}",
                "exportedAt": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "api": self.client.base_url,
                "complete": not self.warnings,
                "skipped": sorted(self.skip),
                "counts": {name: len(value) for name, value in sections.items()},
                "redactedSecrets": redacted,
                "warnings": list(self.warnings),
            },
            **sections,
        }

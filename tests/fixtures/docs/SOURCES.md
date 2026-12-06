# Where these fixtures come from

Nobody here has an Opsgenie account (Opsgenie no longer opens new ones), so the tests run against the example
responses in Opsgenie's own API documentation, downloaded on 2026-12-06 (pages last updated 2025-06-10/11).
Each file is the example **response** under the named heading. The only change is that trailing commas were
removed where the page's example is not valid JSON (marked *edited*). IDs are as printed, including the `alp`
fragments in some of them.

| File | Page | Heading | |
|---|---|---|---|
| `users-list.json` | https://docs.opsgenie.com/docs/user-api | List User | edited |
| `user-get.json` | https://docs.opsgenie.com/docs/user-api | Get User | edited |
| `notification-rules-list.json` | https://docs.opsgenie.com/docs/notification-rule-api | List Notification Rule | |
| `notification-rule-get.json` | https://docs.opsgenie.com/docs/notification-rule-api | Get Notification Rule | |
| `teams-list.json` | https://docs.opsgenie.com/docs/team-api | List Teams | |
| `team-get.json` | https://docs.opsgenie.com/docs/team-api | Get Team | |
| `team-routing-rules-list.json` | https://docs.opsgenie.com/docs/team-routing-rule-api | List Team Routing Rules | |
| `schedules-list.json` | https://docs.opsgenie.com/docs/schedule-api | List Schedules | |
| `schedule-get.json` | https://docs.opsgenie.com/docs/schedule-api | Get Schedule | edited |
| `schedule-overrides-list.json` | https://docs.opsgenie.com/docs/schedule-override-api | List Schedule Overrides | |
| `escalations-list.json` | https://docs.opsgenie.com/docs/escalation-api | List Escalations | edited |
| `integrations-list.json` | https://docs.opsgenie.com/docs/integration-api | List Integrations | |
| `integration-get.json` | https://docs.opsgenie.com/docs/integration-api | Get Integration | |
| `heartbeats-list.json` | https://docs.opsgenie.com/docs/heartbeat-api | List Heartbeats | |

The fake API in `tests/fake.py` serves these, putting the listed object's id and name into the single detail
example, so that a whole account can be exported.

Things the documentation leaves open, and how the exporter copes:

- Only **List Users** documents paging (`limit` default 100, `offset`, `totalCount`, `paging`). The others say
  nothing or, for teams, "without pagination". If one of them ever returns `paging.next`, the export says so
  under `export.warnings` instead of losing data silently.
- `paging` links in the examples are `http://`. They are never followed; offsets are computed on the fixed
  `https` host.
- The Get Schedule example shows a `time-of-day` restriction as a `restrictions` list, while the request
  documentation uses a single `restriction` object. The export keeps whatever the API returns.
- No `Retry-After` is documented for HTTP 429; the documented backoff (`2^attempt × 200 ms`) is used.

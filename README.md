# opsgenie-export

Opsgenie shuts down on **5 April 2027**, and Atlassian deletes the data with it. `opsgenie-export` reads your
account's configuration through the Opsgenie REST API and saves it to one readable YAML (or JSON) file: who
is on which team, the schedules and rotations, overrides, escalation policies, routing rules, notification
rules, integrations and heartbeats.

Use it as a backup, as a record of how on-call worked, or as the input for moving to another tool. The file
keeps Opsgenie's own field names and values, so any tool that understands the Opsgenie API can read it.

It only reads. It needs a read-only API key and changes nothing in Opsgenie.

## Install

Python 3.10 or newer.

```sh
pipx install git+https://github.com/amonitdev/opsgenie-export
```

or, from a checkout: `pip install .`, or without installing: `PYTHONPATH=src python3 -m opsgenie_export`.

## Get a read-only API key

1. In Opsgenie, go to **Settings → App Settings → API Key Management** (account owners and admins only).
2. **Add New API Key**. Give it a name like `export`. Tick **Read** and **Configuration Access** only, and
   leave Create/Update and Delete unticked.
3. Copy the key and save it.
4. When the export is done, delete the key.

A key from a *team* integration is not enough: team keys cannot read account-wide configuration such as users.

## Run

```sh
opsgenie-export                    # asks for the key (not echoed), writes opsgenie-export.yaml
opsgenie-export --region eu        # accounts on the EU instance (app.eu.opsgenie.com)
opsgenie-export -o backup.json     # JSON instead of YAML
```

For scripts, pass the key in the environment without typing it into the command line (`read -rs` does not
echo it and keeps it out of shell history), or with `--api-key-file`:

```sh
read -rs OPSGENIE_API_KEY && export OPSGENIE_API_KEY
opsgenie-export -q
```

| Option | |
|---|---|
| `-o, --output FILE` | where to write; `-` for stdout. Default `opsgenie-export.yaml` |
| `--region us\|eu` | `api.opsgenie.com` (default) or `api.eu.opsgenie.com` |
| `--format yaml\|json` | default: from the file extension |
| `--skip PART` | leave out `notification-rules`, `routing-rules`, `integrations` or `heartbeats`; repeatable |
| `--api-key-file PATH` | read the key from a file |

There is deliberately no option that takes the key itself: it would end up in your shell history and in the
process list.
| `--force` | overwrite an existing output file |
| `-q, --quiet` | no progress messages |

Exit codes: `0` a complete export was written, `2` an export was written but something could not be read
(listed under `export.warnings` in the file), `1` nothing was written.

## What is exported

| Section | From | Notes |
|---|---|---|
| `users` | List Users (paged), Get User `?expand=contact` | with contact methods (e-mail, phone numbers) |
| `users[].notificationRules` | List + Get Notification Rule | steps, time restrictions, repeat |
| `teams` | List Teams, Get Team | with members and their team role |
| `teams[].routingRules` | List Team Routing Rules | criteria, time restrictions, what they notify |
| `schedules` | List Schedules `?expand=rotation`, Get Schedule | rotations with participants, `startDate`/`endDate`, time restrictions |
| `schedules[].overrides` | List Schedule Overrides | |
| `escalations` | List Escalations | rules, delays, recipients, repeat |
| `integrations` | List Integrations, Get Integration | type, team, enabled, alert filter, responders. **Secrets are redacted** |
| `heartbeats` | List Heartbeats | interval, owner team, alert message and priority |

Every object is the `data` object exactly as the API returns it. The tool adds only the three nested lists
above, plus an `export` block at the top:

```yaml
export:
  format: opsgenie-export
  version: 1
  tool: opsgenie-export 0.1.0
  exportedAt: '2026-12-06T16:37:04Z'
  api: https://api.opsgenie.com
  complete: true          # false if anything could not be read
  skipped: []
  counts: {users: 42, teams: 6, schedules: 7, escalations: 6, integrations: 19, heartbeats: 3}
  redactedSecrets: 0
  warnings: []
users:
- id: b5b92115-bfe7-43eb-8c2a-e467f2e5ddc4
  username: john.doe@example.com
  ...
```

## What is not exported

- **Alerts, incidents, notes and alert history.** That is a different, much larger job with its own rate limits.
  Save what you need from it separately before the shutdown.
- Account-wide forwarding rules, alert and notification policies, services, maintenance windows, custom user
  roles, saved searches, and the Jira Service Management / Compass side of a migrated account.
- Integration API keys and other secrets: any field whose name looks like a key, token, secret or password is
  replaced with `[redacted]`. Re-create integrations in the new tool and point your monitoring at the new URLs.
- Who is on call right now (the schedule *timeline*): it can be worked out from rotations and overrides.

## Rate limits, paging and safety

- Requests are sent one at a time. On HTTP 429 or a server error the tool waits `2^attempt × 200 ms`, as
  [Opsgenie recommends](https://docs.opsgenie.com/docs/api-rate-limiting), up to 30 seconds and 8 retries.
  The Configuration domain has the lowest limits; a large account takes a few minutes.
- Users are read in pages of 100 by `offset`, sorted by username, and checked against `totalCount`. The other
  lists are documented as unpaged; if one ever returns a next page, the export says so instead of dropping data.
- The key is sent only to `api.opsgenie.com` or `api.eu.opsgenie.com` over HTTPS. Redirects and the paging URLs
  in responses are never followed. The key is never written to the file or shown in error messages.
- The file holds names, e-mail addresses and phone numbers. It is created readable only by you (`0600`); keep
  it somewhere private.

Not tested against a live Opsgenie account: Opsgenie no longer opens new ones. The tests replay the example
responses from Opsgenie's API documentation (`tests/fixtures/docs/SOURCES.md`). If something comes out
wrong for your account, please open an issue with the warning text (not the file).

## Moving on

Moving to Amonit? Amonit can import your Opsgenie account directly – see https://amonit.dev/opsgenie/

## Development

```sh
PYTHONPATH=src:tests python3 -m unittest discover -s tests -t tests
```

No dependencies besides PyYAML; the tests use only the standard library.

## License

MIT

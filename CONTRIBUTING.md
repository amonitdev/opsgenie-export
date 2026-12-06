# Contributing

Thanks for helping. Opsgenie shuts down on 5 April 2027, so the most valuable contributions are
reports from real accounts: what came out wrong, missing or incomplete.

## Reporting a problem

Open an issue with the tool's version (`opsgenie-export --version`), the command you ran, and the
**warning or error text**. Never attach the export file or your API key: the file holds personal data.
If a response shape surprised the tool, describe it, or paste the JSON with names, e-mails, phone numbers
and ids replaced. Security issues go through [SECURITY.md](SECURITY.md), not issues.

## Changing the code

```sh
PYTHONPATH=src:tests python3 -m unittest discover -s tests -t tests
```

- No new runtime dependencies beyond PyYAML; tests use only the standard library.
- The tool stays **read-only**: GET requests only, to the fixed Opsgenie API hosts.
- Exported objects stay exactly as the API returns them. Add data as a new key, never rename or reshape
  existing fields; bump `export.version` if the file's structure changes incompatibly.
- Every behaviour change comes with a test. Fixtures live in `tests/fixtures/`; say where a new one comes
  from (documentation page, or an anonymised real response) in `tests/fixtures/docs/SOURCES.md` or next to it.
- Keep the README's "What is exported / not exported" tables true.

By contributing you agree that your contribution is licensed under the MIT License of this project.

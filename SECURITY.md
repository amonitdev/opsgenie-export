# Security policy

`opsgenie-export` handles an Opsgenie API key and writes a file full of personal data (names, e-mail
addresses, phone numbers). We take reports about either seriously.

## Reporting a vulnerability

Please **do not open a public issue**. Report it privately through GitHub:
**Security → Report a vulnerability** on this repository (private vulnerability reporting).

Include what you found, how to reproduce it, and what an attacker could gain. Please do not include a real
API key or a real export file; a made-up one is enough.

We aim to acknowledge a report within 3 working days and to ship a fix, or explain why we won't, within
30 days. We are happy to credit you in the release notes.

## Supported versions

Only the latest release gets fixes.

## What we consider in scope

- The API key reaching anything other than `api.opsgenie.com` / `api.eu.opsgenie.com` over HTTPS, or ending
  up in the output file, in error messages, or in logs.
- Secrets from Opsgenie (for example integration API keys) ending up in the output file unredacted.
- The output file being created readable by other users.
- A malicious or compromised API response causing anything beyond a failed export (code execution, writing
  outside the chosen output file, terminal escape injection).

## Handling the export file

The file is created with mode `0600`. Store it like any other credential-adjacent backup, don't attach it to
issues, and delete the Opsgenie API key once the export is done.

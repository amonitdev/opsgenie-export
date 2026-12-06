"""Keep credentials out of the export file."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[redacted]"

# Field names that hold a credential in Opsgenie integration objects (``apiKey`` is in
# Create Integration's response) or plausibly could in integration-specific settings.
SECRET_KEY = re.compile(r"(api_?key|token|secret|password|passwd|private_?key|access_?key|credential)", re.IGNORECASE)


def redact_secrets(value: Any) -> int:
    """Replace secret-looking values in place. Returns how many were replaced."""
    count = 0
    if isinstance(value, dict):
        for key in list(value):
            if isinstance(key, str) and SECRET_KEY.search(key) and isinstance(value[key], (str, int)) and not isinstance(value[key], bool) and value[key] != "":
                value[key] = REDACTED
                count += 1
            else:
                count += redact_secrets(value[key])
    elif isinstance(value, list):
        for item in value:
            count += redact_secrets(item)
    return count


def scrub(value: Any, secret: str) -> Any:
    """Return ``value`` with every occurrence of ``secret`` in strings replaced.

    Opsgenie keys are UUIDs; a string shorter than 16 characters is not a key it accepted,
    and replacing it everywhere would only mangle the export.
    """
    if len(secret) < 16:
        return value
    if isinstance(value, str):
        return value.replace(secret, REDACTED)
    if isinstance(value, dict):
        return {k: scrub(v, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v, secret) for v in value]
    return value

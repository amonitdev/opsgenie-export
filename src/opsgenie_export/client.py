"""A small read-only client for the Opsgenie REST API (v2).

Only GET requests, only to the fixed Opsgenie API hosts, never following redirects
or the paging URLs Opsgenie returns (the documented examples use plain ``http://``,
which would send the key unencrypted). Retries follow Opsgenie's rate limiting
guidance: on HTTP 429 and server errors wait ``2^attempt x 200 ms`` and try again.
"""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

REGIONS: dict[str, str] = {
    "us": "https://api.opsgenie.com",
    "eu": "https://api.eu.opsgenie.com",
}

MAX_BODY_BYTES = 50_000_000
USER_AGENT = "opsgenie-export"


@dataclass
class Response:
    status: int
    headers: Mapping[str, str]
    body: bytes


# (url, headers, timeout) -> Response; raises OSError on connection failure.
Transport = Callable[[str, Mapping[str, str], float], Response]


class OpsgenieError(Exception):
    """A request failed. The message never contains the API key."""

    def __init__(self, message: str, status: int | None = None, path: str | None = None):
        super().__init__(message)
        self.status = status
        self.path = path


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None  # a 3xx comes back as an HTTPError and is reported, never followed


def urllib_transport(url: str, headers: Mapping[str, str], timeout: float) -> Response:
    opener = urllib.request.build_opener(_NoRedirect())
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with opener.open(request, timeout=timeout) as resp:
            body = resp.read(MAX_BODY_BYTES + 1)
            return Response(resp.status, {k.lower(): v for k, v in resp.headers.items()}, body)
    except urllib.error.HTTPError as err:
        with err:
            body = err.read(MAX_BODY_BYTES + 1) if err.fp else b""
            return Response(err.code, {k.lower(): v for k, v in (err.headers or {}).items()}, body)


@dataclass
class Client:
    api_key: str = field(repr=False)
    base_url: str = REGIONS["us"]
    transport: Transport = urllib_transport
    sleep: Callable[[float], None] = time.sleep
    max_retries: int = 8
    timeout: float = 30.0
    requests: int = 0

    def get(self, path: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """GET ``path`` (e.g. ``/v2/users``) and return the decoded JSON body."""
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {
            "Authorization": f"GenieKey {self.api_key}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }

        attempt = 0
        while True:
            if attempt > 0:
                # Opsgenie's documented backoff, with a little jitter, capped at 30 s.
                self.sleep(min(30.0, (2**attempt) * 0.2) * random.uniform(1.0, 1.25))
            self.requests += 1
            try:
                response = self.transport(url, headers, self.timeout)
            except OSError as err:
                if attempt < self.max_retries:
                    attempt += 1
                    continue
                raise OpsgenieError(f"Could not reach Opsgenie for {path}: {type(err).__name__}", None, path) from None

            if response.status == 429 or response.status >= 500:
                if attempt < self.max_retries:
                    attempt += 1
                    continue
                what = "rate limiting requests (HTTP 429)" if response.status == 429 else f"answering HTTP {response.status}"
                raise OpsgenieError(
                    f"Opsgenie kept {what} for {path} after {self.max_retries} retries. Try again later.",
                    response.status,
                    path,
                )

            if response.status != 200:
                raise OpsgenieError(_explain(response, path), response.status, path)

            if len(response.body) > MAX_BODY_BYTES:
                raise OpsgenieError(f"Opsgenie sent more than {MAX_BODY_BYTES} bytes for {path}.", 200, path)
            try:
                body = json.loads(response.body)
            except (ValueError, RecursionError):
                raise OpsgenieError(f"Opsgenie answered {path} with something that is not usable JSON.", 200, path) from None
            if not isinstance(body, dict):
                raise OpsgenieError(f"Opsgenie answered {path} with unexpected JSON.", 200, path)
            return body


def _explain(response: Response, path: str) -> str:
    status = response.status
    if status == 401:
        return (
            "Opsgenie did not accept the API key (HTTP 401). Check the key, and whether the account "
            "is on the US or the EU instance (--region eu)."
        )
    if status == 403:
        return (
            f"The API key may not read {path} (HTTP 403). Use a key from Settings > App Settings > "
            "API Key Management with the rights Read and Configuration Access, not a team integration key."
        )
    if status == 404:
        return f"Opsgenie has no {path} (HTTP 404)."
    if 300 <= status < 400:
        return f"Opsgenie redirected {path} (HTTP {status}); redirects are not followed."
    detail = ""
    try:
        message = json.loads(response.body).get("message")
        if isinstance(message, str):
            detail = f": {message[:200]}"
    except (ValueError, AttributeError):
        pass
    return f"Opsgenie refused {path} (HTTP {status}){detail}."

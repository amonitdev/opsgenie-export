"""Command line: ``opsgenie-export [-o FILE] [--region us|eu] ...``.

Exit codes: 0 complete export written; 2 export written but incomplete (see its
``export.warnings``); 1 nothing written.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence, TextIO

import yaml

from . import __version__
from .client import REGIONS, Client, OpsgenieError, Transport, urllib_transport
from .exporter import OPTIONAL, Exporter
from .redact import scrub

KEY_ENV = "OPSGENIE_API_KEY"

# Printable ASCII only: anything else cannot be a key and could break out of the HTTP header.
KEY_SHAPE = re.compile(r"[\x21-\x7e]{8,200}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def safe_text(message: str) -> str:
    """Names come from the API: strip control characters so they cannot drive the terminal."""
    return _CONTROL.sub("?", message)


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:  # plain, alias-free YAML for humans
        return True


def _str_presenter(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_presenter)


def render(document: dict[str, Any], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    header = (
        "# Opsgenie configuration exported by opsgenie-export.\n"
        "# Contains names, e-mail addresses and phone numbers: keep it private.\n"
    )
    return header + yaml.dump(document, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False, width=120)


def write_private(path: Path, text: str, force: bool) -> None:
    """Write atomically, readable only by the owner."""
    if path.exists() and not force:
        raise FileExistsError(f"{path} exists; use --force to overwrite it.")
    directory = path.parent if str(path.parent) else Path(".")
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=directory)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_key(args: argparse.Namespace, env: Mapping[str, str], stdin: TextIO) -> str:
    if args.api_key_file:
        return Path(args.api_key_file).read_text(encoding="utf-8").strip()
    if env.get(KEY_ENV, "").strip():
        return env[KEY_ENV].strip()
    if stdin.isatty():
        return getpass.getpass("Opsgenie API key (Read + Configuration Access): ").strip()
    return ""


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="opsgenie-export",
        description="Export an Opsgenie account's users, teams, schedules, escalations, integrations and heartbeats to YAML or JSON. Read-only.",
        epilog=f"The API key is read from --api-key-file, else ${KEY_ENV}, else asked for. It is never written to the export.",
    )
    p.add_argument("-o", "--output", default=None, help="output file (default: opsgenie-export.yaml, or .json with --format json; '-' for stdout)")
    p.add_argument("--region", choices=sorted(REGIONS), default="us", help="Opsgenie instance: us (api.opsgenie.com) or eu (api.eu.opsgenie.com); default us")
    p.add_argument("--format", choices=("yaml", "json"), default=None, help="default: from the output file's extension, else yaml")
    p.add_argument("--skip", action="append", default=[], choices=OPTIONAL, metavar="PART", help=f"leave out a part; repeatable: {', '.join(OPTIONAL)}")
    p.add_argument("--api-key-file", metavar="PATH", help="read the API key from this file")
    p.add_argument("--force", action="store_true", help="overwrite the output file")
    p.add_argument("-q", "--quiet", action="store_true", help="no progress on stderr")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    transport: Transport = urllib_transport,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    env = os.environ if env is None else env
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    args = parser().parse_args(argv)

    fmt = args.format or ("json" if (args.output or "").endswith(".json") else "yaml")
    output = args.output or f"opsgenie-export.{fmt}"
    say = (lambda _m: None) if args.quiet else (lambda m: print(safe_text(m), file=stderr, flush=True))

    try:
        key = read_key(args, env, stdin)
    except OSError as err:
        print(f"error: cannot read the API key file: {err.strerror}", file=stderr)
        return 1
    if not key:
        print(f"error: no API key. Set {KEY_ENV}, use --api-key-file, or run in a terminal to be asked.", file=stderr)
        return 1
    if not KEY_SHAPE.fullmatch(key):
        print("error: this does not look like an Opsgenie API key (8-200 printable characters, no spaces).", file=stderr)
        return 1

    if output != "-" and Path(output).exists() and not args.force:
        print(f"error: {output} exists; use --force to overwrite it.", file=stderr)
        return 1

    client = Client(api_key=key, base_url=REGIONS[args.region], transport=transport)
    exporter = Exporter(client, skip=args.skip, progress=say)
    try:
        document = exporter.run()
    except OpsgenieError as err:
        print(f"error: {safe_text(scrub(str(err), key))}", file=stderr)
        print("Nothing was written.", file=stderr)
        return 1

    # Defence in depth: the key must never end up in the file, whatever Opsgenie echoed.
    text = render(scrub(document, key), fmt)

    if output == "-":
        stdout.write(text)
    else:
        try:
            write_private(Path(output), text, args.force)
        except (OSError, FileExistsError) as err:
            print(f"error: cannot write {output}: {err}", file=stderr)
            return 1

    counts = ", ".join(f"{n} {name}" for name, n in document["export"]["counts"].items())
    say(f"Exported {counts} in {client.requests} requests to {output}.")
    if document["export"]["warnings"]:
        say(f"Incomplete: {len(document['export']['warnings'])} warning(s), listed under export.warnings in the file.")
        return 2
    return 0

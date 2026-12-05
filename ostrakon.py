#!/usr/bin/env python3
"""Ostrakon - a local catalog for ancient Greek pottery sherds.

Single-file, standard-library-only command line tool.

Commands
    init    create the local passphrase for this catalog
    add     add one sherd record (shape, fabric, optional grid, optional note)
    show    print one full record by catalog id
    list    print every record in stable id order
    map     ASCII 10x10 findspot grid with per-cell counts, or --cell drilldown
    seed    load a demonstration catalog (idempotent)
    whoami  print the owner identity stored with the passphrase

Storage lives in a local directory (default ``.ostrakon`` next to the working
directory, override with ``--home`` or ``OSTRAKON_HOME``); the catalog and the
passphrase hash are two JSON files written with an atomic replace.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import tempfile
from collections.abc import Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum
from pathlib import Path
from typing import Any

APP_NAME = "Ostrakon"
VERSION = "1.0.0"
PROGRAM = "ostrakon"

# ---------------------------------------------------------------------------
# Domain vocabulary (fixed in code, per the catalog specification)
# ---------------------------------------------------------------------------

SHAPES: tuple[str, ...] = (
    "amphora",
    "kylix",
    "oinochoe",
    "skyphos",
    "lekythos",
    "hydria",
    "krater",
    "bowl",
    "cup",
    "other",
)

FABRICS: tuple[str, ...] = (
    "coarse",
    "fine",
    "cooking",
    "storage",
    "table",
    "other",
)

GRID_LETTERS: str = "ABCDEFGHIJ"
GRID_PATTERN = r"[A-J][0-9]{2}[A-J][0-9]{2}"
GRID_HUMAN = "[A-J]NN[A-J]NN"  # the same grammar, shown to people
GRID_RE = re.compile(GRID_PATTERN)

PBKDF2_ITERATIONS = 200_000
PBKDF2_ALGORITHM = "pbkdf2_hmac_sha256"
SALT_BYTES = 16

# The standard demonstration identity for local evaluation. The passphrase is
# stored only as a PBKDF2 hash, through the same code path as `init`.
DEMO_OWNER_NAME = "cenius"
DEMO_OWNER_EMAIL = "cenius@cenius.ai"
DEMO_PASSPHRASE = "cenius"

DEFAULT_HOME_DIRNAME = ".ostrakon"
CATALOG_FILENAME = "catalog.json"
AUTH_FILENAME = "auth.json"

# ---------------------------------------------------------------------------
# Committed design tokens (source of truth for every rendered surface)
#
# Archetype: cli. Style family: calm-precise. Density: compact.
# Signature: aligned columns, ONE accent for primary status, never colour-only.
# Surface: terminal dark; neutral ramp below; accent is oklch(0.58 0.12 210)
#          expressed here as hex #008ca1 (truecolor ANSI + 256-colour fallback).
# Type: system monospace only, no chrome, box-drawing separators.
# ---------------------------------------------------------------------------

ACCENT_HEX = "#008ca1"
ACCENT_OKLCH = "oklch(0.58 0.12 210)"
ACCENT_RGB = (0x00, 0x8C, 0xA1)
ACCENT_ANSI_256 = 31  # nearest xterm-256 entry to #008ca1


def _truecolor(rgb: tuple[int, int, int]) -> str:
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def _accent_code() -> str:
    """Truecolor when advertised, otherwise the xterm-256 twin of the accent."""
    colorterm = os.environ.get("COLORTERM", "").lower()
    if "truecolor" in colorterm or "24bit" in colorterm:
        return _truecolor(ACCENT_RGB)
    return f"\033[38;5;{ACCENT_ANSI_256}m"


ANSI_RESET = "\033[0m"
ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_ERROR = "\033[38;5;167m"  # semantic error, neutral-safe on dark


@dataclass(frozen=True, slots=True)
class Theme:
    """Colour + border tokens; every renderer takes one of these."""

    colour: bool
    unicode: bool

    # -- colour ------------------------------------------------------------
    def accent(self, text: str) -> str:
        return self._paint(text, _accent_code(), bold=True)

    def dim(self, text: str) -> str:
        return self._paint(text, ANSI_DIM)

    def error(self, text: str) -> str:
        return self._paint(text, ANSI_ERROR, bold=True)

    def _paint(self, text: str, code: str, *, bold: bool = False) -> str:
        if not self.colour:
            return text
        prefix = (ANSI_BOLD if bold else "") + code
        return f"{prefix}{text}{ANSI_RESET}"

    # -- borders -----------------------------------------------------------
    @property
    def vertical(self) -> str:
        return "\u2502" if self.unicode else "|"

    @property
    def horizontal(self) -> str:
        return "\u2500" if self.unicode else "-"

    @property
    def dot(self) -> str:
        """Separator between heading fragments (ASCII-safe with --ascii)."""
        return "\u00b7" if self.unicode else "-"

    @property
    def times(self) -> str:
        return "\u00d7" if self.unicode else "x"

    @property
    def empty_cell(self) -> str:
        return "\u00b7" if self.unicode else "."


def make_theme(*, colour: bool, unicode: bool) -> Theme:
    return Theme(colour=colour, unicode=unicode)


# ---------------------------------------------------------------------------
# Exit codes and errors
# ---------------------------------------------------------------------------


class ExitCode(IntEnum):
    OK = 0
    FAILURE = 1
    USAGE = 2
    AUTH = 3
    VALIDATION = 4
    NOT_FOUND = 5


class OstrakonError(Exception):
    """Base class: carries the process exit code and a safe message."""

    exit_code: ExitCode = ExitCode.FAILURE
    heading: str = "Error"

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class AuthError(OstrakonError):
    exit_code = ExitCode.AUTH


class ValidationError(OstrakonError):
    exit_code = ExitCode.VALIDATION


class NotFoundError(OstrakonError):
    exit_code = ExitCode.NOT_FOUND
    heading = "Not found"


class StoreError(OstrakonError):
    exit_code = ExitCode.FAILURE
    heading = "Storage error"


# ---------------------------------------------------------------------------
# Storage: two JSON documents, atomic replace on every write
# ---------------------------------------------------------------------------


def default_home() -> Path:
    configured = os.environ.get("OSTRAKON_HOME", "").strip()
    return Path(configured) if configured else Path.cwd() / DEFAULT_HOME_DIRNAME


def _atomic_write_json(path: Path, payload: Any, *, mode: int) -> None:
    """Serialise ``payload`` and swap it into place in one rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle_fd, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        with suppress(OSError):
            os.unlink(temporary)
        raise


def _read_json(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except json.JSONDecodeError as exc:
        raise StoreError(
            f"{path} is not valid JSON (line {exc.lineno}, column {exc.colno}).",
            hint="Restore the file from a backup or move it aside to start over.",
        ) from exc
    except OSError as exc:
        raise StoreError(f"Could not read {path}: {exc.strerror}", hint=None) from exc


@dataclass(frozen=True, slots=True)
class Store:
    """The on-disk catalog directory."""

    home: Path

    @property
    def catalog_path(self) -> Path:
        return self.home / CATALOG_FILENAME

    @property
    def auth_path(self) -> Path:
        return self.home / AUTH_FILENAME

    # -- auth --------------------------------------------------------------
    def auth_exists(self) -> bool:
        return self.auth_path.is_file()

    def load_auth(self) -> dict[str, Any] | None:
        if not self.auth_exists():
            return None
        document = _read_json(self.auth_path)
        if not isinstance(document, dict) or "hash" not in document:
            raise StoreError(
                f"{self.auth_path} is not a valid passphrase file.",
                hint=f"Delete {self.auth_path} and run: {PROGRAM} init",
            )
        return document

    def save_auth(self, document: dict[str, Any]) -> None:
        _atomic_write_json(self.auth_path, document, mode=0o600)

    # -- catalog -----------------------------------------------------------
    def load_sherds(self) -> list[dict[str, Any]]:
        if not self.catalog_path.is_file():
            return []
        document = _read_json(self.catalog_path)
        rows = document.get("sherds") if isinstance(document, dict) else None
        if not isinstance(rows, list):
            raise StoreError(
                f"{self.catalog_path} does not contain a sherd list.",
                hint=f"Delete {self.catalog_path} to start an empty catalog.",
            )
        return [row for row in rows if isinstance(row, dict)]

    def save_sherds(self, rows: Iterable[dict[str, Any]]) -> None:
        document = {
            "version": 1,
            "generator": f"{PROGRAM} {VERSION}",
            "sherds": list(rows),
        }
        _atomic_write_json(self.catalog_path, document, mode=0o644)


# ---------------------------------------------------------------------------
# Passphrase gate: PBKDF2-HMAC-SHA256, single local user
# ---------------------------------------------------------------------------


def hash_passphrase(passphrase: str, *, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, iterations
    ).hex()


def build_auth_document(
    passphrase: str, *, owner_name: str, owner_email: str
) -> dict[str, Any]:
    salt = secrets.token_bytes(SALT_BYTES)
    return {
        "version": 1,
        "kdf": PBKDF2_ALGORITHM,
        "iterations": PBKDF2_ITERATIONS,
        "salt": salt.hex(),
        "hash": hash_passphrase(passphrase, salt=salt, iterations=PBKDF2_ITERATIONS),
        "owner": {"name": owner_name, "email": owner_email},
        "created_at": utc_now(),
    }


def verify_passphrase(document: dict[str, Any], passphrase: str) -> bool:
    try:
        salt = bytes.fromhex(str(document["salt"]))
        expected = str(document["hash"])
        iterations = int(document["iterations"])
    except (KeyError, ValueError) as exc:
        raise StoreError(
            "The stored passphrase record is malformed.",
            hint=f"Delete {AUTH_FILENAME} and run: {PROGRAM} init",
        ) from exc
    candidate = hash_passphrase(passphrase, salt=salt, iterations=iterations)
    return hmac.compare_digest(candidate, expected)


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def resolve_passphrase(supplied: str | None, *, allow_prompt: bool) -> str:
    """--passphrase, then $OSTRAKON_PASSPHRASE, then an interactive prompt."""
    if supplied:
        return supplied
    from_env = os.environ.get("OSTRAKON_PASSPHRASE", "")
    if from_env:
        return from_env
    if allow_prompt and sys.stdin.isatty():
        try:
            entered = getpass.getpass("Passphrase: ")
        except (EOFError, KeyboardInterrupt):
            raise AuthError("No passphrase entered.") from None
        if entered:
            return entered
    raise AuthError(
        "No passphrase supplied.",
        hint="Pass --passphrase, set OSTRAKON_PASSPHRASE, or run in a terminal.",
    )


def require_owner(store: Store, supplied: str | None) -> dict[str, Any]:
    """Unlock the catalog or fail closed with exit code 3."""
    document = store.load_auth()
    if document is None:
        raise AuthError(
            "Ostrakon is not initialized.",
            hint=f"Run: {PROGRAM} init",
        )
    passphrase = resolve_passphrase(supplied, allow_prompt=True)
    if not verify_passphrase(document, passphrase):
        raise AuthError("Invalid passphrase")
    return document


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def option_list(values: Sequence[str]) -> str:
    return ", ".join(values)


def _prompt_line(label: str, *, hint: str) -> str:
    prompt = f"{label}"
    if hint:
        prompt += f" [{hint}]"
    prompt += ": "
    try:
        return input(prompt).strip()
    except EOFError:
        raise ValidationError(f"No {label.lower()} entered.") from None


def resolve_vocabulary(
    field: str, raw: str | None, allowed: Sequence[str], *, allow_prompt: bool
) -> str:
    value = (raw or "").strip().lower()
    if not value and allow_prompt and sys.stdin.isatty():
        value = _prompt_line(field.capitalize(), hint=option_list(allowed)).lower()
    if not value:
        raise ValidationError(
            f"Missing required field: {field}.",
            hint=f"Allowed values: {option_list(allowed)}",
        )
    if value not in allowed:
        raise ValidationError(
            f"Invalid {field} '{value}'.",
            hint=f"Allowed values: {option_list(allowed)}",
        )
    return value


def normalize_grid(raw: str | None, *, allow_prompt: bool) -> str:
    """Return a validated uppercase grid reference, or '' when omitted."""
    value = (raw or "").strip().upper()
    if not value and allow_prompt and sys.stdin.isatty():
        value = _prompt_line("Grid reference (blank to skip)", hint="E07C03").upper()
    if not value:
        return ""
    if not GRID_RE.fullmatch(value):
        raise ValidationError(
            f"Invalid grid_reference '{value}'.",
            hint=(
                f"Expected format {GRID_HUMAN} (column A-J, two digits, row A-J, "
                f"two digits), e.g. E07C03. Leave --grid off for a sherd without a findspot."
            ),
        )
    return value


def normalize_note(raw: str | None, *, allow_prompt: bool) -> str:
    value = raw if raw is not None else ""
    if not value.strip() and allow_prompt and sys.stdin.isatty():
        value = _prompt_line("Note (blank to skip)", hint="")
    # Notes are echoed on one aligned line, so fold every run of whitespace.
    return " ".join(value.split())


def cell_of(grid_reference: str) -> tuple[str, str]:
    """Map cell is the first and third letter of the full reference."""
    return grid_reference[0], grid_reference[3]


def format_cell(cell: tuple[str, str]) -> str:
    return f"{cell[0]}/{cell[1]}"


# ---------------------------------------------------------------------------
# Catalog operations
# ---------------------------------------------------------------------------


def next_catalog_id(rows: Sequence[dict[str, Any]]) -> str:
    highest = 0
    for row in rows:
        match = re.fullmatch(r"OSTR-(\d+)", str(row.get("id", "")))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"OSTR-{highest + 1:04d}"


def sort_key(row: dict[str, Any]) -> tuple[int, str]:
    match = re.fullmatch(r"OSTR-(\d+)", str(row.get("id", "")))
    return (int(match.group(1)) if match else 10**9, str(row.get("id", "")))


def sorted_sherds(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=sort_key)


def find_sherd(rows: Sequence[dict[str, Any]], catalog_id: str) -> dict[str, Any]:
    wanted = catalog_id.strip().upper()
    for row in rows:
        if str(row.get("id", "")).upper() == wanted:
            return row
    raise NotFoundError(
        f"No sherd with id {catalog_id}.",
        hint=f"Run: {PROGRAM} list",
    )


def cell_counts(rows: Iterable[dict[str, Any]]) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        reference = str(row.get("grid_reference") or "")
        if not GRID_RE.fullmatch(reference):
            continue
        cell = cell_of(reference)
        counts[cell] = counts.get(cell, 0) + 1
    return counts


def sherds_in_cell(
    rows: Iterable[dict[str, Any]], cell: tuple[str, str]
) -> list[dict[str, Any]]:
    return [
        row
        for row in sorted_sherds(rows)
        if GRID_RE.fullmatch(str(row.get("grid_reference") or ""))
        and cell_of(str(row["grid_reference"])) == cell
    ]


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def colour_enabled(stream: Any, args: argparse.Namespace) -> bool:
    if getattr(args, "no_color", False):
        return False
    if os.environ.get("NO_COLOR") is not None:
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def unicode_enabled(stream: Any, args: argparse.Namespace) -> bool:
    if getattr(args, "ascii_only", False):
        return False
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        "\u2502\u2500\u250c".encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def theme_for(args: argparse.Namespace, stream: Any = None) -> Theme:
    stream = stream if stream is not None else sys.stdout
    return make_theme(
        colour=colour_enabled(stream, args),
        unicode=unicode_enabled(stream, args),
    )


def render_table(
    theme: Theme, headers: Sequence[str], rows: Sequence[Sequence[str]]
) -> list[str]:
    widths = [
        max([len(headers[index]), *(len(row[index]) for row in rows)])
        for index in range(len(headers))
    ]
    border = theme.vertical

    def line(cells: Sequence[str]) -> str:
        body = "".join(
            f"{border} {str(cell).ljust(widths[index])} "
            for index, cell in enumerate(cells)
        )
        return f"   {body}{border}"

    lines = [
        _border_line(theme, widths, "top"),
        line(headers),
        _border_line(theme, widths, "middle"),
    ]
    lines.extend(line(row) for row in rows)
    lines.append(_border_line(theme, widths, "bottom"))
    return lines


def _border_line(theme: Theme, widths: Sequence[int], kind: str) -> str:
    if theme.unicode:
        corners = {
            "top": ("\u250c", "\u252c", "\u2510"),
            "middle": ("\u251c", "\u253c", "\u2524"),
            "bottom": ("\u2514", "\u2534", "\u2518"),
        }
    else:
        corners = {
            "top": ("+", "+", "+"),
            "middle": ("+", "+", "+"),
            "bottom": ("+", "+", "+"),
        }
    left, joint, right = corners[kind]
    segments = [theme.horizontal * (width + 2) for width in widths]
    return f"   {left}{joint.join(segments)}{right}"


def render_map(theme: Theme, counts: dict[tuple[str, str], int]) -> list[str]:
    width = 3
    columns = len(GRID_LETTERS)
    top = _border_repeat(theme, columns, width, "top", indent="   ")
    middle = _border_repeat(theme, columns, width, "middle", indent="   ")
    bottom = _border_repeat(theme, columns, width, "bottom", indent="   ")
    border = theme.vertical

    def row(label: str, cells: Sequence[str]) -> str:
        body = "".join(f"{border}{cell:^{width}}" for cell in cells)
        return f" {label} {body}{border}"

    header = row(" ", list(GRID_LETTERS))
    lines = [top, header, middle]
    for row_letter in GRID_LETTERS:
        cells = []
        for column_letter in GRID_LETTERS:
            count = counts.get((column_letter, row_letter), 0)
            cells.append(theme.empty_cell if count == 0 else _clip_count(count))
        lines.append(row(row_letter, cells))
    lines.append(bottom)
    return lines


def _clip_count(count: int) -> str:
    text = str(count)
    return text if len(text) <= 3 else "999"


def _border_repeat(
    theme: Theme, cells: int, width: int, kind: str, *, indent: str
) -> str:
    if theme.unicode:
        corners = {
            "top": ("\u250c", "\u252c", "\u2510"),
            "middle": ("\u251c", "\u253c", "\u2524"),
            "bottom": ("\u2514", "\u2534", "\u2518"),
        }
    else:
        corners = {
            "top": ("+", "+", "+"),
            "middle": ("+", "+", "+"),
            "bottom": ("+", "+", "+"),
        }
    left, joint, right = corners[kind]
    segment = theme.horizontal * width
    return f"{indent}{left}{joint.join(segment for _ in range(cells))}{right}"


def render_fields(
    theme: Theme, title: str, fields: Sequence[tuple[str, str]]
) -> list[str]:
    label_width = max((len(label) for label, _ in fields), default=0)
    value_width = max((len(value) for _, value in fields), default=0)
    width = min(max(len(title), label_width + value_width + 3), 74)
    lines = [theme.accent(title), theme.horizontal * width]
    for label, value in fields:
        text = f"{label.ljust(label_width)} : {value}"
        lines.append(
            text if len(text) <= 74 else _wrap_field(label, value, label_width)
        )
    return lines


def _wrap_field(label: str, value: str, label_width: int) -> str:
    indent = " " * (label_width + 3)
    width = max(24, 74 - len(indent))
    words = value.split()
    lines: list[str] = []
    current = ""
    for word in words:
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= width:
            current = f"{current} {word}"
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    head = f"{label.ljust(label_width)} : {lines[0] if lines else ''}"
    return "\n".join([head, *(f"{indent}{line}" for line in lines[1:])])


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def grid_display(reference: str) -> str:
    return reference if reference else "(none)"


def emit(lines: Iterable[str], *, stream: Any = None) -> None:
    stream = stream if stream is not None else sys.stdout
    for line in lines:
        print(line, file=stream)


# ---------------------------------------------------------------------------
# JSON output (stable shapes for scripting)
# ---------------------------------------------------------------------------


def emit_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False))


def sherd_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row.get("id", "")),
        "shape": str(row.get("shape", "")),
        "fabric": str(row.get("fabric", "")),
        "grid_reference": str(row.get("grid_reference") or ""),
        "notes": str(row.get("notes") or ""),
    }


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------


def build_store(args: argparse.Namespace) -> Store:
    home = Path(args.home).expanduser() if args.home else default_home()
    return Store(home=home)


def open_store(
    args: argparse.Namespace,
) -> tuple[Store, list[dict[str, Any]], dict[str, Any]]:
    store = build_store(args)
    owner = require_owner(store, args.passphrase)
    return store, store.load_sherds(), owner


def cmd_init(args: argparse.Namespace) -> int:
    store = build_store(args)
    if store.auth_exists():
        raise AuthError(
            f"A passphrase is already set in {store.auth_path}.",
            hint="Delete that file to start over with a new passphrase.",
        )
    passphrase = _new_passphrase(args)
    owner_name, owner_email = _owner_identity(args)
    document = build_auth_document(
        passphrase, owner_name=owner_name, owner_email=owner_email
    )
    store.save_auth(document)
    if args.json:
        emit_json(
            {
                "status": "initialized",
                "home": str(store.home),
                "owner": {"name": owner_name, "email": owner_email},
            }
        )
        return int(ExitCode.OK)
    theme = theme_for(args)
    emit(
        [
            theme.accent("Passphrase set"),
            theme.dim(f"Catalog directory: {store.home}"),
            f"Owner: {owner_name} <{owner_email}>",
            theme.dim("Ostrakon holds no session: every catalog command re-asks."),
            theme.dim(
                f"Next: {PROGRAM} add --shape amphora --fabric fine --grid E07C03"
            ),
        ]
    )
    return int(ExitCode.OK)


def _new_passphrase(args: argparse.Namespace) -> str:
    supplied = args.passphrase or os.environ.get("OSTRAKON_PASSPHRASE", "")
    if supplied:
        if not supplied.strip():
            raise ValidationError("Passphrase must not be empty.")
        return supplied
    if not sys.stdin.isatty():
        raise ValidationError(
            "No passphrase supplied.",
            hint="Pass --passphrase or set OSTRAKON_PASSPHRASE.",
        )
    try:
        first = getpass.getpass("New passphrase: ")
        second = getpass.getpass("Repeat passphrase: ")
    except (EOFError, KeyboardInterrupt):
        raise ValidationError("Passphrase setup cancelled.") from None
    if not first.strip():
        raise ValidationError("Passphrase must not be empty.")
    if first != second:
        raise ValidationError("Passphrases do not match.", hint="Nothing was saved.")
    return first


def _owner_identity(args: argparse.Namespace) -> tuple[str, str]:
    name = (getattr(args, "name", None) or DEMO_OWNER_NAME).strip()
    email = (getattr(args, "email", None) or DEMO_OWNER_EMAIL).strip()
    if not name:
        raise ValidationError("Owner name must not be empty.")
    if "@" not in email:
        raise ValidationError(
            f"Invalid email '{email}'.", hint="Expected a value such as you@example.com"
        )
    return name, email


def cmd_add(args: argparse.Namespace) -> int:
    store, rows, _owner = open_store(args)
    allow_prompt = sys.stdin.isatty()
    shape = resolve_vocabulary("shape", args.shape, SHAPES, allow_prompt=allow_prompt)
    fabric = resolve_vocabulary(
        "fabric", args.fabric, FABRICS, allow_prompt=allow_prompt
    )
    grid = normalize_grid(args.grid, allow_prompt=allow_prompt)
    note = normalize_note(args.note, allow_prompt=allow_prompt)

    row = {
        "id": next_catalog_id(rows),
        "shape": shape,
        "fabric": fabric,
        "grid_reference": grid,
        "notes": note,
    }
    store.save_sherds([*rows, row])
    if args.json:
        emit_json({"status": "created", "sherd": sherd_payload(row)})
        return int(ExitCode.OK)
    theme = theme_for(args)
    fields = [
        ("Shape", shape),
        ("Fabric", fabric),
        ("Grid reference", grid_display(grid)),
    ]
    if note:
        fields.append(("Notes", note))
    emit(render_fields(theme, f"Saved {row['id']}", fields))
    return int(ExitCode.OK)


def cmd_show(args: argparse.Namespace) -> int:
    _store, rows, _owner = open_store(args)
    row = find_sherd(rows, args.id)
    payload = sherd_payload(row)
    if args.json:
        emit_json(payload)
        return int(ExitCode.OK)
    theme = theme_for(args)
    fields = [
        ("Shape", payload["shape"]),
        ("Fabric", payload["fabric"]),
        ("Grid reference", grid_display(payload["grid_reference"])),
    ]
    if payload["notes"]:
        fields.append(("Notes", payload["notes"]))
    emit(render_fields(theme, payload["id"], fields))
    return int(ExitCode.OK)


def cmd_list(args: argparse.Namespace) -> int:
    _store, rows, _owner = open_store(args)
    ordered = sorted_sherds(rows)
    if args.json:
        emit_json(
            {
                "count": len(ordered),
                "sherds": [sherd_payload(row) for row in ordered],
            }
        )
        return int(ExitCode.OK)
    theme = theme_for(args)
    if not ordered:
        emit(
            [
                theme.dim("Catalog is empty."),
                "No sherds yet. Add one with ostrakon add.",
            ]
        )
        return int(ExitCode.OK)
    header = f"{APP_NAME} catalog {theme.dot} {plural(len(ordered), 'sherd')}"
    table_rows = [
        [
            str(row.get("id", "")),
            str(row.get("shape", "")),
            str(row.get("fabric", "")),
            grid_display(str(row.get("grid_reference") or "")),
        ]
        for row in ordered
    ]
    emit([theme.accent(header), ""])
    emit(render_table(theme, ["ID", "SHAPE", "FABRIC", "GRID"], table_rows))
    emit(["", theme.dim(f"Show one record: {PROGRAM} show OSTR-0001")])
    return int(ExitCode.OK)


def cmd_map(args: argparse.Namespace) -> int:
    _store, rows, _owner = open_store(args)
    if args.cell is not None:
        return _map_cell(args, rows)
    counts = cell_counts(rows)
    gridded = sum(counts.values())
    if args.json:
        emit_json(
            {
                "columns": list(GRID_LETTERS),
                "rows": list(GRID_LETTERS),
                "gridded": gridded,
                "total": len(rows),
                "cells": [
                    {"cell": f"{column}/{row}", "count": counts.get((column, row), 0)}
                    for row in GRID_LETTERS
                    for column in GRID_LETTERS
                ],
            }
        )
        return int(ExitCode.OK)
    theme = theme_for(args)
    if gridded == 0:
        emit(
            [
                theme.dim(
                    f"{plural(len(rows), 'sherd')} recorded, none with a grid reference."
                )
                if rows
                else "No sherds yet. Add one with ostrakon add.",
                (
                    "No gridded sherds yet. Add one with: "
                    f"{PROGRAM} add --shape amphora --fabric fine --grid E07C03"
                ),
            ]
        )
        return int(ExitCode.OK)
    summary = (
        f"Findspot grid A-J {theme.times} A-J {theme.dot} {gridded} gridded of "
        f"{plural(len(rows), 'sherd')}"
    )
    emit([theme.accent(summary), ""])
    emit(render_map(theme, counts))
    busiest = max(counts.items(), key=lambda item: item[1])
    emit(
        [
            "",
            theme.dim(
                f"{theme.empty_cell} = no sherds; numbers are sherd counts per cell "
                f"(column {theme.times} row). Busiest: {format_cell(busiest[0])} "
                f"with {busiest[1]}."
            ),
            theme.dim(f"Drill into a cell: {PROGRAM} map --cell E07C03"),
        ]
    )
    return int(ExitCode.OK)


def _map_cell(args: argparse.Namespace, rows: Sequence[dict[str, Any]]) -> int:
    reference = (args.cell or "").strip().upper()
    if not GRID_RE.fullmatch(reference):
        raise ValidationError(
            f"Invalid cell reference '{args.cell}'.",
            hint=f"Expected format {GRID_HUMAN} (column A-J, two digits, row A-J, "
            "two digits), e.g. E07C03.",
        )
    cell = cell_of(reference)
    matches = sherds_in_cell(rows, cell)
    if args.json:
        emit_json(
            {
                "cell": format_cell(cell),
                "reference": reference,
                "count": len(matches),
                "ids": [str(row.get("id", "")) for row in matches],
            }
        )
        return int(ExitCode.OK)
    theme = theme_for(args)
    if not matches:
        emit(
            [
                f"No sherds in cell {format_cell(cell)}.",
                theme.dim(
                    f"Add one with: {PROGRAM} add --grid {reference} --shape amphora --fabric fine"
                ),
            ]
        )
        return int(ExitCode.OK)
    header = f"Cell {format_cell(cell)} {theme.dot} {plural(len(matches), 'sherd')}"
    table_rows = [
        [
            str(row.get("id", "")),
            str(row.get("grid_reference", "")),
            str(row.get("shape", "")),
            str(row.get("fabric", "")),
        ]
        for row in matches
    ]
    emit([theme.accent(header), ""])
    emit(render_table(theme, ["ID", "GRID", "SHAPE", "FABRIC"], table_rows))
    return int(ExitCode.OK)


def cmd_whoami(args: argparse.Namespace) -> int:
    store, rows, owner = open_store(args)
    identity = owner.get("owner") if isinstance(owner, dict) else None
    name = str((identity or {}).get("name", DEMO_OWNER_NAME))
    email = str((identity or {}).get("email", DEMO_OWNER_EMAIL))
    counts = cell_counts(rows)
    if args.json:
        emit_json(
            {
                "owner": {"name": name, "email": email},
                "home": str(store.home),
                "sherds": len(rows),
                "gridded": sum(counts.values()),
            }
        )
        return int(ExitCode.OK)
    theme = theme_for(args)
    emit(
        render_fields(
            theme,
            "Ostrakon owner",
            [
                ("User", name),
                ("Email", email),
                ("Catalog", str(store.home)),
                (
                    "Sherds",
                    f"{len(rows)} recorded, {sum(counts.values())} gridded",
                ),
            ],
        )
    )
    return int(ExitCode.OK)


# ---------------------------------------------------------------------------
# Demonstration seed (idempotent, non-interactive)
# ---------------------------------------------------------------------------

SEED_RECORDS: tuple[dict[str, str], ...] = (
    {
        "shape": "amphora",
        "fabric": "fine",
        "grid_reference": "E07C03",
        "notes": "Rim sherd with matt-painted banding; worn glaze on the interior.",
    },
    {
        "shape": "kylix",
        "fabric": "fine",
        "grid_reference": "E08C03",
        "notes": "Offset handle stump, black gloss inside, reserved band below rim.",
    },
    {
        "shape": "oinochoe",
        "fabric": "coarse",
        "grid_reference": "E07C04",
        "notes": "Trefoil lip fragment with heavy lime encrustation.",
    },
    {
        "shape": "skyphos",
        "fabric": "table",
        "grid_reference": "B02F09",
        "notes": "Base ring with two graffiti letters scored underneath.",
    },
    {
        "shape": "lekythos",
        "fabric": "fine",
        "grid_reference": "B03F09",
        "notes": "Shoulder fragment, fugitive white ground, palmette in dilute glaze.",
    },
    {
        "shape": "hydria",
        "fabric": "storage",
        "grid_reference": "H09A02",
        "notes": "Vertical handle section; fabric contains abundant gold mica.",
    },
    {
        "shape": "krater",
        "fabric": "coarse",
        "grid_reference": "H09A03",
        "notes": "Thick wall with a reserved panel, three joining pieces kept together.",
    },
    {
        "shape": "bowl",
        "fabric": "cooking",
        "grid_reference": "D04G07",
        "notes": "Soot blackened exterior; clinky fabric, well levigated.",
    },
    {
        "shape": "cup",
        "fabric": "table",
        "grid_reference": "D04G07",
        "notes": "Rim sherd with a dipinto in red ochre, reading partly 'KAL'.",
    },
    {
        "shape": "amphora",
        "fabric": "storage",
        "grid_reference": "D05G07",
        "notes": "Toe fragment, stamped handle, possibly Rhodian.",
    },
    {
        "shape": "bowl",
        "fabric": "fine",
        "grid_reference": "",
        "notes": "Surface find from the sieve; no findspot recorded beyond trench.",
    },
    {
        "shape": "other",
        "fabric": "coarse",
        "grid_reference": "",
        "notes": "Undiagnostic body sherd retained as a fabric reference sample.",
    },
    {
        "shape": "kylix",
        "fabric": "fine",
        "grid_reference": "J10J10",
        "notes": "",
    },
    {
        "shape": "hydria",
        "fabric": "coarse",
        "grid_reference": "A01A01",
        "notes": "",
    },
)


def seeded_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": f"OSTR-{index:04d}",
            "shape": record["shape"],
            "fabric": record["fabric"],
            "grid_reference": record["grid_reference"],
            "notes": record["notes"],
        }
        for index, record in enumerate(SEED_RECORDS, start=1)
    ]


def cmd_seed(args: argparse.Namespace) -> int:
    store = build_store(args)
    created_auth = False
    if not store.auth_exists():
        passphrase = (
            args.passphrase
            or os.environ.get("OSTRAKON_PASSPHRASE", "")
            or DEMO_PASSPHRASE
        )
        store.save_auth(
            build_auth_document(
                passphrase,
                owner_name=DEMO_OWNER_NAME,
                owner_email=DEMO_OWNER_EMAIL,
            )
        )
        created_auth = True

    rows = store.load_sherds()
    inserted = 0
    if not rows:
        store.save_sherds(seeded_catalog())
        inserted = len(SEED_RECORDS)
    total = len(store.load_sherds())

    if args.json:
        emit_json(
            {
                "status": "seeded",
                "home": str(store.home),
                "passphrase_created": created_auth,
                "inserted": inserted,
                "sherds": total,
            }
        )
        return int(ExitCode.OK)
    theme = theme_for(args)
    lines: list[str] = []
    if inserted:
        lines.append(theme.accent(f"Seeded {inserted} demonstration sherds"))
    else:
        lines.append(
            theme.dim(f"Catalog already holds {total} sherds; nothing inserted")
        )
    if created_auth:
        lines.append(
            theme.accent(
                f"Demo passphrase set \u00b7 {DEMO_OWNER_NAME} / {DEMO_PASSPHRASE}"
            )
        )
        lines.append(theme.dim(f"Demo sign-in: {DEMO_OWNER_EMAIL} / {DEMO_PASSPHRASE}"))
    else:
        lines.append(theme.dim("Passphrase untouched (already set)"))
    lines.append(theme.dim(f"Catalog: {store.home}"))
    lines.append(
        theme.dim(f"Next: OSTRAKON_PASSPHRASE={DEMO_PASSPHRASE} {PROGRAM} list")
    )
    emit(lines)
    return int(ExitCode.OK)


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------


def add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--passphrase",
        metavar="TEXT",
        help="passphrase for the local gate (else $OSTRAKON_PASSPHRASE, else a prompt)",
    )
    parser.add_argument(
        "--home",
        metavar="DIR",
        help=f"catalog directory (default: $OSTRAKON_HOME or ./{DEFAULT_HOME_DIRNAME})",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit stable JSON on stdout"
    )
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colour")
    parser.add_argument(
        "--ascii",
        dest="ascii_only",
        action="store_true",
        help="force pure-ASCII borders (default: auto-detect the terminal)",
    )


def build_parser() -> argparse.ArgumentParser:
    epilog = (
        "exit codes: 0 ok, 2 usage, 3 auth, 4 validation, 5 unknown id\n"
        "examples:\n"
        f"  {PROGRAM} init --passphrase 'my local passphrase'\n"
        f"  {PROGRAM} add --shape amphora --fabric fine --grid E07C03 --note 'Rim sherd'\n"
        f"  {PROGRAM} list\n"
        f"  {PROGRAM} show OSTR-0001\n"
        f"  {PROGRAM} map\n"
        f"  {PROGRAM} map --cell E07C03\n"
        f"  {PROGRAM} seed                 # load the demonstration catalog\n"
        f"  {PROGRAM} list --json | jq .   # scriptable output"
    )
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description=(
            "Ostrakon - a local catalog for ancient Greek pottery sherds. "
            "Ships a passphrase gate, fixed shape/fabric vocabularies, "
            "OSTR-#### catalog ids and a 10x10 ASCII findspot grid."
        ),
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM} {VERSION}")
    subparsers = parser.add_subparsers(dest="command", metavar="command")

    init_parser = subparsers.add_parser(
        "init",
        help="create the local passphrase for this catalog",
        description="Store a PBKDF2 hash of a new passphrase.",
    )
    add_common_options(init_parser)
    init_parser.add_argument(
        "--name", metavar="TEXT", help="owner name recorded with the hash"
    )
    init_parser.add_argument(
        "--email", metavar="TEXT", help="owner email recorded with the hash"
    )
    init_parser.set_defaults(handler=cmd_init)

    add_parser = subparsers.add_parser(
        "add",
        help="add one sherd record",
        description="Validate and save one sherd record.",
    )
    add_common_options(add_parser)
    add_parser.add_argument(
        "--shape", metavar="VALUE", help=f"required, one of: {option_list(SHAPES)}"
    )
    add_parser.add_argument(
        "--fabric", metavar="VALUE", help=f"required, one of: {option_list(FABRICS)}"
    )
    add_parser.add_argument(
        "--grid",
        metavar="REF",
        help=f"optional findspot reference, {GRID_HUMAN}, e.g. E07C03",
    )
    add_parser.add_argument("--note", metavar="TEXT", help="optional free-text note")
    add_parser.set_defaults(handler=cmd_add)

    show_parser = subparsers.add_parser(
        "show",
        help="print one full record by catalog id",
        description="Print one record: shape, fabric, grid, notes.",
    )
    add_common_options(show_parser)
    show_parser.add_argument("id", metavar="ID", help="catalog id, e.g. OSTR-0001")
    show_parser.set_defaults(handler=cmd_show)

    list_parser = subparsers.add_parser(
        "list",
        help="list every record in id order",
        description="List catalog rows in stable id order.",
    )
    add_common_options(list_parser)
    list_parser.set_defaults(handler=cmd_list)

    map_parser = subparsers.add_parser(
        "map",
        help="10x10 findspot grid, or --cell drilldown",
        description="Aggregate sherds onto the A-J by A-J findspot grid.",
    )
    add_common_options(map_parser)
    map_parser.add_argument(
        "--cell",
        metavar="REF",
        help="list the sherds in one cell; full reference, e.g. E07C03",
    )
    map_parser.set_defaults(handler=cmd_map)

    seed_parser = subparsers.add_parser(
        "seed",
        help="load a demonstration catalog (idempotent)",
        description=(
            "Create the demo passphrase if none is set and insert the demonstration "
            "sherds when the catalog is empty. Safe to re-run."
        ),
    )
    add_common_options(seed_parser)
    seed_parser.set_defaults(handler=cmd_seed)

    whoami_parser = subparsers.add_parser(
        "whoami",
        help="print the owner identity and catalog size",
        description="Show the owner identity stored with the passphrase (requires unlock).",
    )
    add_common_options(whoami_parser)
    whoami_parser.set_defaults(handler=cmd_whoami)

    return parser


def report_error(error: OstrakonError, theme: Theme) -> None:
    print(theme.error(error.heading), file=sys.stderr)
    print(f"  {error.message}", file=sys.stderr)
    if error.hint:
        print(theme.dim(f"  hint: {error.hint}"), file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if getattr(args, "command", None) is None:
        parser.print_help(sys.stdout)
        return int(ExitCode.OK)
    try:
        return int(args.handler(args))
    except OstrakonError as error:
        report_error(error, theme_for(args, stream=sys.stderr))
        return int(error.exit_code)
    except BrokenPipeError:  # e.g. `ostrakon list | head`
        with suppress(OSError):
            sys.stdout.close()
        return int(ExitCode.OK)
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

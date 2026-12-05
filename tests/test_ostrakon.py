"""End-to-end tests for the Ostrakon CLI.

Every test drives the real program in a subprocess with an isolated catalog
directory and a passphrase supplied through the environment, exactly the way a
user (or a script) would.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PROJECT_ROOT / "ostrakon.py"
PASSPHRASE = "trench-passphrase"


def run(
    *arguments: str,
    home: Path,
    passphrase: str | None = PASSPHRASE,
    expect: int | None = 0,
) -> subprocess.CompletedProcess[str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"OSTRAKON_HOME", "OSTRAKON_PASSPHRASE", "NO_COLOR"}
    }
    environment["OSTRAKON_HOME"] = str(home)
    if passphrase is not None:
        environment["OSTRAKON_PASSPHRASE"] = passphrase
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        capture_output=True,
        text=True,
        env=environment,
        cwd=str(home.parent),
        check=False,
    )
    if expect is not None:
        assert completed.returncode == expect, (
            f"expected exit {expect}, got {completed.returncode}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return completed


@pytest.fixture()
def home(tmp_path: Path) -> Path:
    directory = tmp_path / "catalog"
    directory.mkdir()
    return directory


@pytest.fixture()
def unlocked(home: Path) -> Path:
    run("init", home=home)
    return home


def add(
    home: Path, *arguments: str, expect: int = 0
) -> subprocess.CompletedProcess[str]:
    return run("add", *arguments, home=home, expect=expect)


# ---------------------------------------------------------------------------
# T1 - passphrase gate and JSON store
# ---------------------------------------------------------------------------


def test_init_stores_a_hash_and_exits_zero(home: Path) -> None:
    completed = run("init", home=home)
    assert "Passphrase set" in completed.stdout
    auth = json.loads((home / "auth.json").read_text(encoding="utf-8"))
    assert auth["kdf"] == "pbkdf2_hmac_sha256"
    assert auth["iterations"] >= 100_000
    assert PASSPHRASE not in json.dumps(auth), "the raw passphrase must never be stored"
    assert auth["owner"]["email"] == "cenius@cenius.ai"
    assert (home / "auth.json").stat().st_mode & 0o077 == 0, "auth file must be private"


def test_init_refuses_a_second_passphrase(home: Path) -> None:
    run("init", home=home)
    completed = run("init", home=home, expect=3)
    assert "already set" in completed.stderr


def test_wrong_passphrase_hides_the_catalog(home: Path) -> None:
    run("init", home=home)
    add(home, "--shape", "amphora", "--fabric", "fine")
    completed = run("list", home=home, passphrase="wrong", expect=3)
    assert "Invalid passphrase" in completed.stderr
    assert "OSTR-0001" not in completed.stdout


def test_catalog_commands_require_init(home: Path) -> None:
    completed = run("list", home=home, expect=3)
    assert "not initialized" in completed.stderr
    assert not (home / "catalog.json").exists()


def test_empty_list_invites_the_first_add(unlocked: Path) -> None:
    completed = run("list", home=unlocked)
    assert "No sherds yet. Add one with ostrakon add." in completed.stdout


# ---------------------------------------------------------------------------
# T2 - add: ids, validation, optional grid and notes
# ---------------------------------------------------------------------------


def test_add_echoes_every_field_and_generates_the_first_id(unlocked: Path) -> None:
    completed = add(
        unlocked,
        "--shape",
        "amphora",
        "--fabric",
        "fine",
        "--grid",
        "E07C03",
        "--note",
        "Rim sherd",
    )
    for fragment in ("OSTR-0001", "amphora", "fine", "E07C03", "Rim sherd"):
        assert fragment in completed.stdout
    stored = json.loads((unlocked / "catalog.json").read_text(encoding="utf-8"))
    assert stored["sherds"][0]["id"] == "OSTR-0001"


def test_add_without_grid_stores_an_empty_reference(unlocked: Path) -> None:
    completed = add(unlocked, "--shape", "amphora", "--fabric", "fine")
    assert "(none)" in completed.stdout
    stored = json.loads((unlocked / "catalog.json").read_text(encoding="utf-8"))
    assert stored["sherds"][0]["grid_reference"] == ""


def test_add_rejects_an_unknown_shape_without_writing(unlocked: Path) -> None:
    completed = add(unlocked, "--shape", "spaceship", "--fabric", "fine", expect=4)
    assert "shape" in completed.stderr
    assert "amphora" in completed.stderr and "kylix" in completed.stderr
    assert not (unlocked / "catalog.json").exists()


def test_add_rejects_an_unknown_fabric_without_writing(unlocked: Path) -> None:
    completed = add(unlocked, "--shape", "amphora", "--fabric", "plastic", expect=4)
    assert "fabric" in completed.stderr
    assert "coarse" in completed.stderr and "storage" in completed.stderr
    assert not (unlocked / "catalog.json").exists()


def test_add_rejects_a_malformed_grid_without_writing(unlocked: Path) -> None:
    completed = add(
        unlocked,
        "--shape",
        "amphora",
        "--fabric",
        "fine",
        "--grid",
        "E7N3",
        expect=4,
    )
    assert "[A-J]NN[A-J]NN" in completed.stderr
    assert "E07C03" in completed.stderr
    assert not (unlocked / "catalog.json").exists()


def test_add_requires_shape(unlocked: Path) -> None:
    completed = add(unlocked, "--fabric", "fine", expect=4)
    assert "shape" in completed.stderr
    assert "Allowed values" in completed.stderr


def test_successive_adds_get_distinct_sequential_ids(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine")
    add(unlocked, "--shape", "kylix", "--fabric", "coarse")
    listed = run("list", home=unlocked).stdout
    assert "OSTR-0001" in listed and "OSTR-0002" in listed
    assert listed.index("OSTR-0001") < listed.index("OSTR-0002")
    assert "OSTR-0001" in run("show", "OSTR-0001", home=unlocked).stdout
    assert "OSTR-0002" in run("show", "OSTR-0002", home=unlocked).stdout


# ---------------------------------------------------------------------------
# T3 - show
# ---------------------------------------------------------------------------


def test_show_prints_the_full_record(unlocked: Path) -> None:
    add(
        unlocked,
        "--shape",
        "bowl",
        "--fabric",
        "fine",
        "--grid",
        "B02F09",
        "--note",
        "Base sherd",
    )
    completed = run("show", "OSTR-0001", home=unlocked)
    for fragment in ("OSTR-0001", "bowl", "fine", "B02F09", "Notes", "Base sherd"):
        assert fragment in completed.stdout


def test_show_omits_the_notes_line_when_there_is_no_note(unlocked: Path) -> None:
    add(unlocked, "--shape", "bowl", "--fabric", "fine")
    completed = run("show", "OSTR-0001", home=unlocked)
    assert "Notes" not in completed.stdout


def test_show_marks_a_missing_grid_as_none(unlocked: Path) -> None:
    add(unlocked, "--shape", "bowl", "--fabric", "fine")
    assert "(none)" in run("show", "OSTR-0001", home=unlocked).stdout


def test_show_unknown_id_fails_non_zero(unlocked: Path) -> None:
    add(unlocked, "--shape", "bowl", "--fabric", "fine")
    completed = run("show", "OSTR-9999", home=unlocked, expect=5)
    assert "No sherd with id OSTR-9999" in completed.stderr
    assert "Traceback" not in completed.stderr


# ---------------------------------------------------------------------------
# T4 - findspot map
# ---------------------------------------------------------------------------


def test_map_counts_sherds_per_cell(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine", "--grid", "E07C03")
    add(unlocked, "--shape", "kylix", "--fabric", "coarse", "--grid", "E08C03")
    completed = run("map", home=unlocked)
    # one row per grid letter, ten cells per row
    for letter in "ABCDEFGHIJ":
        assert any(
            line.startswith(f" {letter} ") for line in completed.stdout.splitlines()
        )
    e_row = next(
        line for line in completed.stdout.splitlines() if line.startswith(" C ")
    )
    assert " 2 " in e_row, f"cell E/C should read 2, got: {e_row!r}"


def test_map_cell_drilldown_lists_both_ids(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine", "--grid", "E07C03")
    add(unlocked, "--shape", "kylix", "--fabric", "coarse", "--grid", "E08C03")
    completed = run("map", "--cell", "E07C03", home=unlocked)
    assert "OSTR-0001" in completed.stdout
    assert "OSTR-0002" in completed.stdout


def test_map_rejects_a_malformed_cell_reference(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine", "--grid", "E07C03")
    completed = run("map", "--cell", "E7N3", home=unlocked, expect=4)
    assert "[A-J]NN[A-J]NN" in completed.stderr
    assert "E07C03" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_map_ignores_sherds_without_a_grid(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine", "--grid", "E07C03")
    add(unlocked, "--shape", "bowl", "--fabric", "fine")
    payload = json.loads(run("map", "--json", home=unlocked).stdout)
    assert payload["gridded"] == 1
    assert payload["total"] == 2


def test_map_with_no_gridded_sherds_explains_the_empty_state(unlocked: Path) -> None:
    add(unlocked, "--shape", "bowl", "--fabric", "fine")
    completed = run("map", home=unlocked)
    assert "No gridded sherds yet" in completed.stdout
    assert "--grid" in completed.stdout


# ---------------------------------------------------------------------------
# T5 - list
# ---------------------------------------------------------------------------


def test_list_rows_show_id_shape_fabric_and_grid(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine", "--grid", "E07C03")
    add(unlocked, "--shape", "bowl", "--fabric", "coarse")
    listed = run("list", home=unlocked).stdout
    assert "OSTR-0001" in listed and "E07C03" in listed
    assert "OSTR-0002" in listed and "(none)" in listed
    assert "amphora" in listed and "coarse" in listed


def test_list_keeps_stable_id_order(unlocked: Path) -> None:
    for shape in ("amphora", "kylix", "bowl"):
        add(unlocked, "--shape", shape, "--fabric", "fine")
    payload = json.loads(run("list", "--json", home=unlocked).stdout)
    assert [row["id"] for row in payload["sherds"]] == [
        "OSTR-0001",
        "OSTR-0002",
        "OSTR-0003",
    ]


# ---------------------------------------------------------------------------
# API contract: stable JSON shapes and the demonstration seed
# ---------------------------------------------------------------------------


def test_json_contract_for_create_list_show_and_map(unlocked: Path) -> None:
    created = json.loads(
        add(
            unlocked,
            "--shape",
            "hydria",
            "--fabric",
            "storage",
            "--grid",
            "H09A02",
            "--json",
        ).stdout
    )
    assert created["status"] == "created"
    assert created["sherd"] == {
        "id": "OSTR-0001",
        "shape": "hydria",
        "fabric": "storage",
        "grid_reference": "H09A02",
        "notes": "",
    }
    listed = json.loads(run("list", "--json", home=unlocked).stdout)
    assert listed["count"] == 1 and listed["sherds"][0]["id"] == "OSTR-0001"
    shown = json.loads(run("show", "OSTR-0001", "--json", home=unlocked).stdout)
    assert shown["shape"] == "hydria"
    assert json.loads(
        run("map", "--cell", "H09A02", "--json", home=unlocked).stdout
    ) == {
        "cell": "H/A",
        "reference": "H09A02",
        "count": 1,
        "ids": ["OSTR-0001"],
    }


def test_seed_creates_the_demo_passphrase_and_is_idempotent(home: Path) -> None:
    first = run("seed", home=home, passphrase=None)
    assert "Seeded 14 demonstration sherds" in first.stdout
    assert "cenius" in first.stdout
    second = run("seed", home=home, passphrase=None)
    assert "nothing inserted" in second.stdout
    listed = json.loads(run("list", "--json", home=home, passphrase="cenius").stdout)
    assert listed["count"] == 14
    assert listed["sherds"][0]["id"] == "OSTR-0001"
    # demo identity is recorded and readable through the gate
    whoami = json.loads(run("whoami", "--json", home=home, passphrase="cenius").stdout)
    assert whoami["owner"] == {"name": "cenius", "email": "cenius@cenius.ai"}


def test_seed_never_overwrites_an_existing_passphrase(home: Path) -> None:
    run("init", home=home)
    run("seed", home=home, passphrase=None)
    assert run("list", home=home, passphrase=PASSPHRASE).returncode == 0
    assert run("list", home=home, passphrase="cenius", expect=3).returncode == 3


def test_data_writes_are_atomic_and_readable_json(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine")
    payload = json.loads((unlocked / "catalog.json").read_text(encoding="utf-8"))
    assert payload["version"] == 1
    leftovers = [path.name for path in unlocked.iterdir() if path.name.endswith(".tmp")]
    assert leftovers == []


# ---------------------------------------------------------------------------
# CLI UX contract
# ---------------------------------------------------------------------------


def test_bare_invocation_prints_help_and_exits_zero(home: Path) -> None:
    completed = run(home=home, passphrase=None)
    assert "usage: ostrakon" in completed.stdout
    assert "seed" in completed.stdout


def test_version_flag(home: Path) -> None:
    assert "ostrakon 1.0.0" in run("--version", home=home, passphrase=None).stdout


def test_every_subcommand_has_help(home: Path) -> None:
    for command in ("init", "add", "show", "list", "map", "seed", "whoami"):
        completed = run(command, "--help", home=home, passphrase=None)
        assert "usage: ostrakon" in completed.stdout, command


def test_results_go_to_stdout_and_errors_to_stderr(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine")
    listed = run("list", home=unlocked)
    assert "OSTR-0001" in listed.stdout and listed.stderr == ""
    failed = run("show", "OSTR-4242", home=unlocked, expect=5)
    assert failed.stdout == ""
    assert "No sherd with id OSTR-4242" in failed.stderr


def test_ascii_flag_emits_pure_ascii(unlocked: Path) -> None:
    add(unlocked, "--shape", "amphora", "--fabric", "fine", "--grid", "E07C03")
    completed = run("list", "--ascii", home=unlocked)
    completed.stdout.encode("ascii")  # raises if any non-ASCII sneaks in


def test_demo_script_runs_end_to_end() -> None:
    completed = subprocess.run(
        ["bash", str(PROJECT_ROOT / "demo.sh")],
        capture_output=True,
        text=True,
        env={**os.environ, "NO_COLOR": "1"},
        cwd=str(PROJECT_ROOT),
        check=False,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "OSTR-0001" in completed.stdout
    assert "Invalid passphrase" in completed.stdout
    assert "Nothing was saved" in completed.stdout

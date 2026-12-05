# Installing Ostrakon

Ostrakon is one Python file plus a test suite. Nothing is compiled, no service
is registered, and no system package is installed.

## Prerequisites (already on a normal Linux/macOS machine)

| Requirement | Detail |
| ----------- | ------ |
| Python | 3.11 or newer, the system interpreter (`python3 --version`) |
| pip | ships with Python (`python3 -m pip --version`) |
| Terminal | any UTF-8 terminal; `--ascii` forces pure-ASCII output |

Install these with your operating system's package manager. Ostrakon's own
installer never uses `sudo`, `apt-get`, `brew`, or any other system installer.

## 1. Install dependencies, install the entry point, seed the demo catalog

```bash
bash install.sh
```

This runs, in order, and then exits:

1. `python3 -m pip install --upgrade pip setuptools wheel`
2. `python3 -m pip install -r requirements.txt`
3. `python3 -m pip install --no-build-isolation -e .` (the `ostrakon` console script)
4. `python3 -c "import ostrakon"` (import self-check)
5. `python3 ostrakon.py seed` (demo passphrase + 14 sherds, idempotent)

Re-running `install.sh` is safe: pip is idempotent and `seed` inserts nothing
when the catalog already holds records.

## 2. Seed the demonstration catalog (only if you skipped step 1)

```bash
python3 ostrakon.py seed
```

The catalog directory defaults to `./.ostrakon`. Point it somewhere else with
`OSTRAKON_HOME=/path/to/dir` (or `--home DIR`).

## 3. Run it

```bash
python3 ostrakon.py --help
OSTRAKON_PASSPHRASE=cenius python3 ostrakon.py list
OSTRAKON_PASSPHRASE=cenius python3 ostrakon.py map --cell E07C03
```

Or, with the console entry point installed in step 1:

```bash
OSTRAKON_PASSPHRASE=cenius ostrakon list
```

There is no server to start: Ostrakon is a one-shot command line tool.

## 4. Set your own passphrase

```bash
python3 ostrakon.py init --passphrase 'your own passphrase'
```

`init` refuses to run when a passphrase already exists. To replace the demo
passphrase, delete `.ostrakon/auth.json` first (the catalog is untouched).

## 5. Run the tests

```bash
python3 -m pip install -r requirements.txt
python3 -m pytest
```

No network, no fixtures to download, no manual steps.

## Troubleshooting

| Symptom | Fix |
| ------- | --- |
| `Ostrakon is not initialized.` | Run `python3 ostrakon.py init` or `python3 ostrakon.py seed` |
| `No passphrase supplied.` | Pass `--passphrase`, set `OSTRAKON_PASSPHRASE`, or run in a terminal |
| `Invalid passphrase` | The catalog is locked; the demo passphrase is `cenius` |
| Box characters look wrong | Add `--ascii` (or set an ASCII-only locale) |
| `Invalid passphrase` on a fresh shell | `OSTRAKON_HOME` points at a different catalog directory than the one you seeded |

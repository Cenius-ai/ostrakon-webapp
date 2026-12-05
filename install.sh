#!/usr/bin/env bash
# Ostrakon install: project-level dependencies only (no system packages, no
# services), then a demonstration catalog so the first command shows real data.
# It installs, seeds, and EXITS - starting the tool is a separate command.
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"

printf '==> Refreshing build tooling (pip, setuptools, wheel)\n'
if ! "$PY" -m pip install --quiet --upgrade --disable-pip-version-check \
    pip setuptools wheel; then
  printf 'note: could not refresh pip/setuptools/wheel (offline?); continuing\n'
fi

printf '==> Installing project requirements from requirements.txt\n'
"$PY" -m pip install --quiet --disable-pip-version-check -r requirements.txt

printf '==> Installing the ostrakon console entry point (editable, offline)\n'
"$PY" -m pip install --quiet --no-build-isolation --disable-pip-version-check -e .

printf '==> Verifying the module imports\n'
"$PY" -c 'import ostrakon; print("ostrakon", ostrakon.VERSION, "imported OK")'

printf '==> Seeding the demonstration catalog (idempotent)\n'
"$PY" ostrakon.py seed

cat <<'EOF'

Setup complete.

  Demo account ....... username: cenius   passphrase: cenius
  Seed catalog ....... 14 sherds, 12 with findspot grid references

Try it:
  OSTRAKON_PASSPHRASE=cenius ostrakon list
  OSTRAKON_PASSPHRASE=cenius ostrakon map
  OSTRAKON_PASSPHRASE=cenius ostrakon map --cell E07C03
  bash demo.sh

Full tour of the whole tool (non-interactive):
  bash demo.sh
EOF

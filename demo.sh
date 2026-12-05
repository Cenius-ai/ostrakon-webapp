#!/usr/bin/env bash
# Ostrakon demonstration - exercises the whole tool non-interactively against a
# throwaway catalog directory. Safe to run any number of times; needs no network
# and no configuration.
#
#   bash demo.sh
#
# The passphrase used is the standard demo credential (cenius / cenius).
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
CLI=("$PY" "ostrakon.py")

DEMO_HOME="$(mktemp -d)"
cleanup() { rm -rf "$DEMO_HOME"; }
trap cleanup EXIT

export OSTRAKON_HOME="$DEMO_HOME"
export OSTRAKON_PASSPHRASE="cenius"
# A recorded demo wants the tool's own error text next to its successful output.
exec 2>&1

rule() { printf '%s\n' "------------------------------------------------------------"; }
step() {
  printf '\n$ %s\n' "$*"
}
run() {
  step "$PY ostrakon.py $*"
  "${CLI[@]}" "$@"
}
expect_failure() {
  step "$PY ostrakon.py $*"
  local status=0
  set +e
  "${CLI[@]}" "$@"
  status=$?
  set -e
  printf '(exit %d)\n' "$status"
}
demo_start() {
  local total=0
  if [ -f "$DEMO_HOME/catalog.json" ]; then
    total="$("${CLI[@]}" list --json 2>/dev/null | grep -c '"id"' || true)"
  fi
  printf 'Nothing was saved: the catalog still holds %s sherds.\n' "$total"
}

rule
printf 'Ostrakon - ancient Greek pottery sherd catalog\n'
printf 'A single-file, standard-library Python CLI (no database, no network).\n'
rule

run --version
step "ostrakon.py --help"
"${CLI[@]}" --help

printf '\n%s\n' "=== 1. Local passphrase gate ================================"
run init --passphrase "$OSTRAKON_PASSPHRASE"
expect_failure init --passphrase "another-passphrase"
printf 'Only one local passphrase is stored, so the second init is refused.\n'
expect_failure list --passphrase "not-the-passphrase"
printf 'Wrong passphrase: no catalog rows were printed.\n'

printf '\n%s\n' "=== 2. Cataloguing sherds =================================="
run add --shape amphora --fabric fine --grid E07C03 \
  --note "Rim sherd with matt-painted banding; worn glaze on the interior."
run add --shape kylix --fabric fine --grid E08C03 \
  --note "Offset handle stump, black gloss inside, reserved band below rim."
run add --shape skyphos --fabric table --grid B02F09
run add --shape bowl --fabric cooking --note "Soot blackened exterior; clinky fabric."

printf '\n%s\n' "=== 3. Validation is field-level and writes nothing ========"
expect_failure add --shape spaceship --fabric fine
expect_failure add --shape amphora --fabric plastic
expect_failure add --shape amphora --fabric fine --grid E7N3
demo_start

printf '\n%s\n' "=== 4. Catalogue listing ==================================="
run list

printf '\n%s\n' "=== 5. One full record ====================================="
run show OSTR-0001
run show OSTR-0004
expect_failure show OSTR-9999

printf '\n%s\n' "=== 6. Findspot grid map ==================================="
run map
run map --cell E07C03
expect_failure map --cell E7N3

printf '\n%s\n' "=== 7. Scriptable output ==================================="
step "ostrakon.py list --json"
"${CLI[@]}" list --json | sed -n '1,14p'
printf '  ... (full document with --json)\n'
step "ostrakon.py whoami"
"${CLI[@]}" whoami

printf '\n%s\n' "=== 8. Demonstration seed on a fresh directory ============="
FRESH_HOME="$(mktemp -d)"
trap 'rm -rf "$DEMO_HOME" "$FRESH_HOME"' EXIT
OSTRAKON_HOME="$FRESH_HOME" OSTRAKON_PASSPHRASE="" "${CLI[@]}" seed
OSTRAKON_HOME="$FRESH_HOME" OSTRAKON_PASSPHRASE="cenius" "${CLI[@]}" map
printf 'Re-running seed is a no-op:\n'
OSTRAKON_HOME="$FRESH_HOME" OSTRAKON_PASSPHRASE="" "${CLI[@]}" seed

rule
printf 'Demo complete. Try it yourself:\n'
printf '  python3 ostrakon.py seed\n'
printf '  OSTRAKON_PASSPHRASE=cenius python3 ostrakon.py list\n'
printf '  OSTRAKON_PASSPHRASE=cenius python3 ostrakon.py map --cell E07C03\n'
rule

# Using Ostrakon

Everything below is copy-pasteable. The demo catalog is created by
`python3 ostrakon.py seed` and lives in `./.ostrakon`.

## 1. Unlock the catalog

The first run stores a passphrase hash; every later catalog command asks for it
again (there is no session).

```bash
python3 ostrakon.py init --passphrase 'field-2024'
```

In a terminal the passphrase can be typed twice instead:

```bash
python3 ostrakon.py init
```

In a script, the passphrase comes from `--passphrase` or
`$OSTRAKON_PASSPHRASE` so nothing blocks waiting for input:

```bash
export OSTRAKON_PASSPHRASE=field-2024
python3 ostrakon.py list
```

A wrong passphrase prints `Invalid passphrase` on stderr, exits `3`, and prints
no catalog rows.

## 2. Add a sherd

```bash
python3 ostrakon.py add \
  --shape amphora \
  --fabric fine \
  --grid E07C03 \
  --note 'Rim sherd with matt-painted banding'
```

```
Saved OSTR-0001
─────────────────────────────────────────────────
Shape          : amphora
Fabric         : fine
Grid reference : E07C03
Notes          : Rim sherd with matt-painted banding
```

- `--shape` — one of `amphora, kylix, oinochoe, skyphos, lekythos, hydria,
  krater, bowl, cup, other`
- `--fabric` — one of `coarse, fine, cooking, storage, table, other`
- `--grid` — optional; must match `[A-J]NN[A-J]NN` (e.g. `E07C03`)
- `--note` — optional free text

Ids are generated sequentially from the highest existing id, so a second add
becomes `OSTR-0002`. Rejected input exits `4`, names the field, lists the
allowed values, and writes nothing:

```bash
$ python3 ostrakon.py add --shape spaceship --fabric fine
Error
  Invalid shape 'spaceship'.
  hint: Allowed values: amphora, kylix, oinochoe, skyphos, lekythos, hydria, krater, bowl, cup, other

$ python3 ostrakon.py add --shape amphora --fabric fine --grid E7N3
Error
  Invalid grid_reference 'E7N3'.
  hint: Expected format [A-J]NN[A-J]NN (column A-J, two digits, row A-J, two digits), e.g. E07C03. Leave --grid off for a sherd without a findspot.
```

Run `add` in a terminal with no flags and it prompts for each field, showing
the allowed values. Add without `--grid` to record a sherd that contributes to
no map cell.

## 3. List the catalog

```bash
python3 ostrakon.py list
```

```
Ostrakon catalog · 4 sherds

   ┌───────────┬─────────┬─────────┬────────┐
   │ ID        │ SHAPE   │ FABRIC  │ GRID   │
   ├───────────┼─────────┼─────────┼────────┤
   │ OSTR-0001 │ amphora │ fine    │ E07C03 │
   │ OSTR-0002 │ kylix   │ fine    │ E08C03 │
   │ OSTR-0003 │ skyphos │ table   │ B02F09 │
   │ OSTR-0004 │ bowl    │ cooking │ (none) │
   └───────────┴─────────┴─────────┴────────┘
```

Rows always come back in id order. An empty catalog says
`No sherds yet. Add one with ostrakon add.` and exits `0`.

## 4. Show one record

```bash
python3 ostrakon.py show OSTR-0001
```

The record prints shape, fabric, the grid reference (or `(none)`), and a
`Notes` line only when a note exists. An unknown id prints
`No sherd with id OSTR-9999.` on stderr and exits `5`.

## 5. Findspot map

```bash
python3 ostrakon.py map
```

Cells are indexed by the first and third letter of the reference, so `E07C03`
and `E08C03` both land in cell `E/C` — the map shows `2` there, not a presence
marker. Sherds without a grid reference are excluded. With no gridded sherds at
all, the map prints an empty-state line inviting
`ostrakon add --shape amphora --fabric fine --grid E07C03`.

Drill into one cell:

```bash
python3 ostrakon.py map --cell E07C03
```

```
Cell E/C · 2 sherds

   ┌───────────┬────────┬─────────┬────────┐
   │ ID        │ GRID   │ SHAPE   │ FABRIC │
   ├───────────┼────────┼─────────┼────────┤
   │ OSTR-0001 │ E07C03 │ amphora │ fine   │
   │ OSTR-0002 │ E08C03 │ kylix   │ fine   │
   └───────────┴────────┴─────────┴────────┘
```

A malformed reference (`E7N3`) prints the expected format and exits `4` — no
traceback.

## 6. Script it

Every command accepts `--json` for a stable document on stdout:

```bash
python3 ostrakon.py list --json
python3 ostrakon.py show OSTR-0001 --json
python3 ostrakon.py map --json
python3 ostrakon.py map --cell E07C03 --json
```

Results go to stdout and diagnostics to stderr, so pipes stay clean. Colour is
automatic on a TTY only; `NO_COLOR=1` or `--no-color` turns it off and
`--ascii` forces pure-ASCII borders.

## 7. Identity

```bash
python3 ostrakon.py whoami
```

Prints the owner recorded with the passphrase (`cenius <cenius@cenius.ai>` in
the demo catalog), the catalog directory, and how many sherds are gridded.

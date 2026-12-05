# Ostrakon — complete Full-stack app command-line tool example app

Ostrakon is a single-file, standard-library-only Python command-line catalog for ancient Greek pottery sherds: it records each sherd's shape and fabric classification plus an optional findspot grid reference, lists an…. That's **Ostrakon** — a Apache-2.0-licensed, open-source command-line tool in Full-stack app you can self-host and modify freely. Fork Ostrakon, run it, or [remix it on cenius.ai](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp) for a custom Ostrakon build with full rebrand rights.


[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE) ![Stack](https://img.shields.io/badge/Stack-Full--stack%20app-3b82f6) [![Built with cenius.ai](https://img.shields.io/badge/Built%20with-cenius.ai-8b5cf6)](https://cenius.ai)

[![Open in cenius.ai](https://img.shields.io/badge/▶%20Open%20%26%20edit%20in-cenius.ai-8b5cf6?style=for-the-badge)](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp)

> **▶ [Open & edit in cenius.ai](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp)** — one click to an editable workspace: describe changes in plain English, get an instant preview, one-click deploy and host. Modifications made on the platform come with full rebrand & relicense rights.

_Local clone? See [Quick start](#quick-start) below. cenius.ai is the zero-setup path._

## Demo

![Ostrakon demo — command-line tool built with Full-stack app](.github/media/hero.gif)

📽 **[Watch the walkthrough](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp)** — plays on cenius.ai · [MP4 file](.github/media/demo.mp4)

## Screenshots

<img src=".github/media/shot-1.png" width="32%" alt="Ostrakon command-line tool screenshot 1"/> <img src=".github/media/shot-2.png" width="32%" alt="Ostrakon command-line tool screenshot 2"/>

## Quick start

```bash
./install.sh   # installs dependencies + seeds demo data
```

See [`INSTALL.md`](INSTALL.md) for full setup and usage instructions.

## Architecture

`./install.sh` gets you from a fresh clone to a running instance with sample data in a single step. The Full-stack app codebase (22 files) is self-contained — no external services needed to evaluate it. Top-level layout: `tests/`. See [`INSTALL.md`](INSTALL.md) for complete setup instructions.

## Features

- Record a sherd with shape and fabric classification
- Browse the sherd catalog
- Findspot grid reference map

## Usage guide

Everything below is copy-pasteable. The demo catalog is created by
`python3 ostrakon.py seed` and lives in `./.ostrakon`.

### 1. Unlock the catalog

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

### 2. Add a sherd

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

_Full guide: [`USAGE.md`](USAGE.md)_

## FAQ

### How do I run Ostrakon on my own server?

Grab the repo and run `./install.sh` — it handles packages and seed data in one go. After that, [`INSTALL.md`](INSTALL.md) walks you through starting the server. No external accounts required.

### Is it possible to white-label Ostrakon for a client?

Absolutely. [Open it on cenius.ai](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp) and remix it there — platform modifications come with full rebrand and relicense rights over your derivative, so the result is entirely yours.

### Is Ostrakon editable without a developer?

Open it on [cenius.ai](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp) and describe the changes you want in plain English — the platform modifies the app and gives you a new, downloadable build.

### Which technology stack does Ostrakon use?

Ostrakon runs on Full-stack app. This repo holds the full production source: you can inspect every part of it before deploying. Highlights include record a sherd with shape and fabric classification.

### Is Ostrakon free for commercial use?

It is. Apache-2.0 licensing means you can build a product on it, sell it, or use it inside a company with no fees. Details: [LICENSE](LICENSE).

## License & rebranding

Released under the [Apache License 2.0](LICENSE) (© 2026 Cenius AI) — free for personal and commercial use. The Cenius name/logo are trademarks (see NOTICE).

**Need a customized version?** [Remix this app on cenius.ai](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp) — modifications made on the platform come with **full rebrand & relicense rights** over your derivative.

## Built with cenius.ai

This entire application — code, design, seeded demo data — was generated on **[cenius.ai](https://cenius.ai)** from a plain-English description.

- 🚀 [Build your own app on cenius.ai](https://cenius.ai)
- 🎛️ [Remix Ostrakon on the marketplace](https://cenius.ai/marketplace/p/ostrakon?ref=gh&utm_campaign=ostrakon-webapp) — open it in a workspace, prompt for changes, and ship your own version.

More open-source apps: [the Cenius-ai catalog](https://github.com/Cenius-ai) · [showcase index](https://github.com/Cenius-ai/showcase)

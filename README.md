# Brew Desk

A small macOS desktop app that opens a local web dashboard for managing Homebrew.

Double-click the app and your default browser opens a localhost-only dashboard. No cloud service, no account, no external network dependency.

## Features

- Installed formulae and casks with version comparison and outdated highlighting
- Repository search and install with live task output
- One-click upgrade, uninstall (including cask `--zap`), reinstall
- Version pin / unpin for formulae
- Cleanup preview and `brew cleanup`
- Autoremove preview and execution
- Top-level package filter via `brew leaves`
- Package detail drawer: dependencies, dependents, recent log, homepage
- Services view: list/start/stop/restart Homebrew services
- Diagnostics view: `brew doctor` and `brew config`
- Installed-size estimate in MB
- Floating task window with minimize-to-corner, drag, copy, and clear

## Architecture

The shipped app is a compact Swift native macOS app:

- `swift/BrewDesk/main.swift` — launcher, single-instance lock, app lifecycle
- `swift/BrewDesk/BrewServer.swift` — localhost HTTP server and auth
- `swift/BrewDesk/Routes.swift` — API routing
- `swift/BrewDesk/Functions.swift` — brew JSON/text helpers and data aggregation
- `swift/BrewDesk/BrewRunner.swift` — safe `Process` wrapper with UTF-8 output decoding
- `swift/BrewDesk/TaskManager.swift` — serialized background tasks
- `swift/BrewDesk/index.html` — the single-file web UI
- `swift/build-app.sh` — builds `Brew Desk.app`
- `swift/smoke.sh` — read-only smoke test for a running server

The earlier Python implementation and its tests are kept in `brew_desk/` and `tests/` as a reference implementation. The installed app uses the Swift version.

## Requirements

- macOS 11+
- Apple Silicon Mac (paths are currently tuned for `/opt/homebrew`)
- Homebrew installed at `/opt/homebrew/bin/brew`
- Xcode command line tools / Swift compiler to rebuild

## Build

```bash
cd swift
./build-app.sh
```

This creates `swift/Brew Desk.app` (usually under 1 MB). The script copies the Swift binary, `index.html`, app icon, writes a minimal `Info.plist`, and ad-hoc signs the bundle.

To install manually:

```bash
cp -R "swift/Brew Desk.app" "$HOME/Applications/Brew Desk.app"
```

## Run

Double-click `Brew Desk.app`, or:

```bash
open "$HOME/Applications/Brew Desk.app"
```

Only one instance runs at a time. If an instance is already running, another launch reopens the existing dashboard in the browser.

For headless smoke testing, set `BREWDESK_NO_OPEN=1` to prevent automatically opening a browser.

## Security model

- HTTP server binds only `127.0.0.1` on an ephemeral port.
- Each launch generates a random CSRF token and injects it into the served HTML.
- All `POST` API calls require `X-Brew-Desk-Token`.
- If an `Origin` header is present it must equal `http://<host>`.
- Package and service names are validated with `^[A-Za-z0-9._@+-]+$`, must be non-empty, and cannot start with `-`.
- All brew writes run through one serialized queue.
- All brew invocations use argv arrays, never shell interpolation.
- Command output is UTF-8 decoded with replacement characters for invalid bytes.
- Request bodies are capped at 64 KB.

## API

Read endpoints:

- `GET /`
- `GET /api/token`
- `GET /api/packages`
- `GET /api/search?q=...`
- `GET /api/package-detail?name=...&kind=formula|cask`
- `GET /api/task/<id>?since=<index>`
- `GET /api/autoremove/preview`
- `GET /api/cleanup/preview`
- `GET /api/doctor`
- `GET /api/config`
- `GET /api/services`

Write endpoints (require token header):

- `POST /api/upgrade` `{ "names": ["..."], "kind": "formula"|"cask" }`
- `POST /api/install` `{ "name": "...", "kind": "formula"|"cask" }`
- `POST /api/uninstall` `{ "name": "...", "kind": "formula"|"cask", "zap": false }`
- `POST /api/reinstall` `{ "name": "...", "kind": "formula"|"cask" }`
- `POST /api/pin` `{ "name": "...", "kind": "formula"|"cask", "pinned": true }`
- `POST /api/update` `{}`
- `POST /api/cleanup` `{}`
- `POST /api/autoremove` `{}`
- `POST /api/service` `{ "name": "...", "action": "start"|"stop"|"restart" }`

## Tests

Python reference tests:

```bash
/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v
```

Swift app smoke test against a running instance:

```bash
swift/smoke.sh http://127.0.0.1:<port>
```

The smoke script checks the HTML, token, packages JSON structure, services, doctor, config, cleanup preview, and rejection of unauthenticated writes.

## Notes

- `brew doctor` may exit non-zero for warnings. The UI treats that as a warning state, not an API error.
- `brew services list --json` may return an empty list; the UI handles that with an empty state.
- Installed sizes are approximate allocated file sizes from installation directories.
- This app intentionally does not implement parallel brew writes, tap management, bundle/Brewfile workflows, `brew link/unlink`, or developer commands.

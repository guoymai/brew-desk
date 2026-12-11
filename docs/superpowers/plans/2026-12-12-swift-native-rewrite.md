# Swift Native Rewrite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the py2app/Python backend with a compact Swift native macOS app while keeping the existing Web UI and API behavior, reducing installed app size from ~32 MB to a few MB.

**Architecture:** A Swift command-line executable hosts a localhost HTTP server, serves the existing `index.html`, calls `brew` through `Process`, and implements the same JSON/task/auth contracts as the Python backend. Package it manually as a `.app` with `Contents/MacOS/BrewDesk` and `Contents/Resources/index.html`.

**Tech Stack:** Swift 6.4, Foundation, POSIX/Network socket HTTP server, JSONSerialization, Dispatch, Process, manual `.app` bundle.

**Spec:** `docs/superpowers/specs/2026-12-12-swift-native-rewrite-design.md`

## Global Constraints

- Preserve existing frontend unchanged except for CSRF token substitution at serve time.
- Bind only `127.0.0.1`, ephemeral port.
- Every POST write endpoint requires `X-Brew-Desk-Token`; Origin must match Host when present.
- All brew invocations use argv arrays, `--` before package names, and `HOMEBREW_NO_AUTO_UPDATE=1` / `HOMEBREW_NO_ENV_HINTS=1`.
- Decode brew output as UTF-8 with replacement for invalid bytes.
- All write brew commands are serialized through one dispatch queue/lock.
- No real write brew commands during tests or smoke.
- Replace installed app only after Swift version passes smoke tests.

## Review Focus

1. **API compatibility** → all existing endpoints return the same top-level keys. Test: endpoint smoke script checks keys.
2. **Auth parity** → missing/wrong token POST returns 403 and does not invoke brew. Test: smoke script calls POST with no token.
3. **Safe argv** → package names with options/semicolons are rejected before Process. Test: Swift unit test or source assertion.
4. **UTF-8 output** → invalid bytes are replaced, never crash. Test: Swift unit test with Data bytes.
5. **App size** → resulting app must be <10 MB. Test: `du -sh` check.

---

### Task 1: Swift HTTP/Brew backend skeleton

**Files:**
- Create: `swift/BrewDesk/main.swift`
- Create: `swift/BrewDesk/BrewServer.swift`
- Create: `swift/BrewDesk/BrewRunner.swift`
- Create: `swift/BrewDesk/TaskManager.swift`

**Interfaces:**
- Consumes: existing `brew_desk/index.html`.
- Produces:
  - `BrewServer` with `start() throws -> URL`.
  - Auth/token handling.
  - Route dispatcher compatible with Python endpoints.

- [ ] **Step 1: Add smoke test script skeleton**

Create `swift/smoke.sh` that takes URL and checks `/`, `/api/token`, `/api/packages`, `/api/services`, `/api/doctor`, `/api/config`, `/api/cleanup/preview`, and unauthorized POST returns 403.

- [ ] **Step 2: Implement Swift package skeleton**

- `main.swift`: build server, print URL, open browser via `NSWorkspace.shared.open`.
- `BrewRunner.swift`: `runJSON`, `runText`, `runTask`, env, UTF-8 decode.
- `TaskManager.swift`: task records and outputs.
- `BrewServer.swift`: POSIX socket server or Foundation-based socket; parse HTTP requests; route.

- [ ] **Step 3: Compile**

```bash
swiftc -O -swift-version 6 swift/BrewDesk/*.swift -o swift/BrewDesk/brewdesk
```
Expected: success.

### Task 2: Implement endpoint compatibility

**Files:**
- Modify: `swift/BrewDesk/BrewServer.swift`
- Modify: `swift/BrewDesk/BrewRunner.swift`

**Interfaces:**
- Consumes: Task 1 skeleton.
- Produces: all existing JSON endpoints.

- [ ] **Step 1: Implement read endpoints**

- `/api/packages`: reproduce build_packages merge including leaf and size_mb.
- `/api/search`: parse `brew search --formula/--cask` text.
- `/api/package-detail`: deps/uses/log.
- `/api/autoremove/preview`, `/api/doctor`, `/api/config`, `/api/services`, `/api/cleanup/preview`.

- [ ] **Step 2: Implement write endpoints**

- `/api/upgrade`, `/api/install`, `/api/uninstall`, `/api/cleanup`, `/api/update`, `/api/pin`, `/api/autoremove`, `/api/service`, `/api/reinstall`.
- Validate package/service names and actions.
- Create tasks and return `{task_id,status}`.
- `/api/task/<id>` returns incremental output.

- [ ] **Step 3: Compile and local smoke**

Run compiled binary directly, then `swift/smoke.sh`.
Expected: all read endpoints 200 with expected top-level keys; unauthorized POST 403.

### Task 3: Package compact app and replace installed app

**Files:**
- Create: `swift/build-app.sh`
- Output: `~/Applications/Brew Desk.app`

**Interfaces:**
- Consumes: compiled binary + existing `brew_desk/index.html`.
- Produces: compact `.app`.

- [ ] **Step 1: Build app bundle script**

- Create clean temp app.
- Copy binary to `Contents/MacOS/BrewDesk`.
- Copy `index.html` to `Contents/Resources/index.html`.
- Write minimal Info.plist.
- Code sign ad-hoc if needed.

- [ ] **Step 2: Smoke-test built app**

Start app binary, run smoke.sh.

- [ ] **Step 3: Replace installed app**

Only after smoke passes, remove `~/Applications/Brew Desk.app` and copy clean compact app.
Expected size <10 MB; no nested `Contents/Contents`.

- [ ] **Step 4: Final verification**

Run smoke against installed app; record size; ledger result.

## Execution Notes

- Keep Python implementation intact in scratch workspace for reference.
- Do not run real brew write commands.
- If POSIX socket implementation is too complex, use Swift `Network.framework` or `NWListener`; still no third-party dependencies.

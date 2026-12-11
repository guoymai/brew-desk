# Upgrade Progress, Uninstall, Cleanup, Size Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add task-based upgrade progress, safe uninstall, Homebrew cleanup preview/action, and installed-size display to Brew Desk.

**Architecture:** Extend the existing task manager to handle all brew write operations (install/upgrade/uninstall/cleanup), add preview parsing for `brew cleanup -n`, and enrich package data with cached disk usage. The frontend reuses a shared progress panel and adds clear confirmations for destructive operations.

**Tech Stack:** Python 3.12 stdlib, `http.server`, `subprocess.Popen`, `os.walk`, `unittest`, plain HTML/CSS/JS, py2app.

**Spec:** `docs/superpowers/specs/2026-12-12-upgrade-progress-uninstall-cleanup-size-design.md`

## Global Constraints

- Only listen on `127.0.0.1`.
- Every POST requires `X-Brew-Desk-Token` and same-origin/Host validation.
- All brew write operations share `upgrade_lock` and use `_brew_env()` (auto-update disabled).
- Package names: non-empty, not starting with `-`, matching `^[A-Za-z0-9._@+-]+$`, passed after `--`.
- No direct `rm`; cleanup always via `brew cleanup`.
- Frontend must not use `innerHTML`; brew-derived text rendered with text nodes.
- Installed size is approximate disk usage in MB, not download size.

## Review Focus

1. **Upgrade progress task must not widen scope** → upgrade argv is exactly `brew upgrade --formula/--cask -- <validated names>`; no bare `--force`. Test: `test_upgrade_task_argv` in Task 1.
2. **cask zap confirmation clarity** → default uninstall is non-zap; zap only on explicit request, argv includes `--zap`. Test: `test_uninstall_zap_argv` in Task 1.
3. **cleanup preview does not mutate** → preview only runs `brew cleanup -n`, reports item count and estimate; no write. Test: `test_cleanup_preview_parses_and_summarizes` in Task 1.
4. **destructive POST without token/origin** → 403, no task, no subprocess. Test: `test_write_endpoints_require_token` in Task 1.
5. **size display with missing directory** → `size_mb: None`, no crash. Test: `test_package_size_missing_directory` in Task 1.

---

### Task 1: Backend task operations, cleanup preview, and size

**Files:**
- Modify: `brew_desk/server.py`
- Modify: `tests/test_server.py`

**Interfaces:**
- Consumes: `_tasks`, `_tasks_lock`, `upgrade_lock`, `start_install`, `get_task`, `SAFE_NAME`, `brew_json`, `_brew_env`.
- Produces:
  - `start_upgrade(names: list[str], kind: str) -> dict | None`
  - `start_uninstall(name: str, kind: str, zap: bool = False) -> dict | None`
  - `cleanup_preview() -> dict`
  - `start_cleanup() -> dict`
  - `build_packages()` now includes `size_mb` per package.
  - Extended `make_handler` with `upgrade_task_fn`, `uninstall_fn`, `cleanup_preview_fn`, `cleanup_fn`.

- [ ] **Step 1: Write failing tests**

Append to `tests/test_server.py`:

```python
def test_upgrade_task_argv(self):
    fake = mock.MagicMock(); fake.stdout = iter(["==> Upgrading gh\n"]); fake.wait.return_value = 0
    with mock.patch("subprocess.Popen", return_value=fake) as popen:
        task = server.start_upgrade(["gh"], "formula")
    self.assertEqual(task["status"], "running")
    self.assertEqual(popen.call_args.args[0][1:], ["upgrade", "--formula", "--", "gh"])

def test_uninstall_zap_argv(self):
    fake = mock.MagicMock(); fake.stdout = iter([]); fake.wait.return_value = 0
    with mock.patch("subprocess.Popen", return_value=fake) as popen:
        server.start_uninstall("some-app", "cask", zap=True)
    self.assertEqual(popen.call_args.args[0][1:], ["uninstall", "--cask", "--zap", "--", "some-app"])
    with mock.patch("subprocess.Popen", return_value=fake) as popen:
        server.start_uninstall("some-app", "cask", zap=False)
    self.assertEqual(popen.call_args.args[0][1:], ["uninstall", "--cask", "--", "some-app"])

def test_cleanup_preview_parses_and_summarizes(self):
    output = "Would remove: /path/a (2 files, 1.5MB)\nWould remove: /path/b (3 files, 2.0MB)\n"
    result = type("R", (), {"returncode": 0, "stdout": output, "stderr": ""})()
    with mock.patch("subprocess.run", return_value=result):
        payload = server.cleanup_preview()
    self.assertEqual(payload["item_count"], 2)
    self.assertAlmostEqual(payload["estimated_mb"], 3.5)
    self.assertEqual(len(payload["lines"]), 2)

def test_write_endpoints_require_token(self):
    calls = []
    handler = server.make_handler(
        lambda: {"packages": []},
        lambda names, kind: {"ok": True, "output": "", "returncode": 0},
        search_fn=lambda q: {"results": [], "error": None},
        install_fn=lambda name, kind: {"task_id": "i", "status": "running"},
        task_fn=lambda tid, since=0: None,
        upgrade_task_fn=lambda names, kind: calls.append("upgrade") or {"task_id": "u", "status": "running"},
        uninstall_fn=lambda name, kind, zap=False: calls.append("uninstall") or {"task_id": "d", "status": "running"},
        cleanup_preview_fn=lambda: {"lines": [], "item_count": 0, "estimated_mb": 0, "error": None},
        cleanup_fn=lambda: {"task_id": "c", "status": "running"},
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    body = json.dumps({"name": "gh", "kind": "formula"}).encode()
    try:
        for path in ("/api/uninstall", "/api/cleanup"):
            req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}", data=body, headers={"Content-Type": "application/json"}, method="POST")
            with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 403)
        self.assertEqual(calls, [])
    finally:
        httpd.shutdown(); httpd.server_close()

def test_package_size_missing_directory(self):
    with mock.patch.object(server, "_size_mb", return_value=None):
        payload = server.build_packages()
    self.assertTrue(all(p["size_mb"] is None for p in payload["packages"]))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: FAIL with missing functions / unexpected keyword arguments.

- [ ] **Step 3: Implement generic task runner and operations**

In `brew_desk/server.py`:
- Refactor `start_install`’s inner `run()` into `_start_process_task(argv_builder: Callable[[], list[str]], label: str) -> dict | None`, preserving task output limit and shared lock. `start_install` delegates to it.
- `start_upgrade`: validate names (non-empty list, each safe), kind in formula/cask; argv `brew upgrade --formula/--cask -- *names`.
- `start_uninstall`: validate name/kind; `zap` only allowed for cask; argv `brew uninstall --formula/--cask [--zap] -- name`.
- `start_cleanup`: no args; argv `brew cleanup`.
- `cleanup_preview`: run `brew cleanup -n` with `_brew_env()`, parse lines starting `Would remove:`; sum sizes with regex `([\d.]+)\s*(B|KB|MB|GB)` into MB; return `{lines, item_count, estimated_mb, error}`.
- Add `size_mb` to each package in `build_packages()` via `_size_mb(kind, name, installed_version)`.

- [ ] **Step 4: Implement `_size_mb`**

- Formula path: `/opt/homebrew/Cellar/<name>/<version>`, cask: `/opt/homebrew/Caskroom/<token>/<version>`.
- Use `os.walk` + `os.lstat`/`os.stat` `st_blocks * 512`, return rounded MB (1 decimal), cache by path for 5 minutes in `_size_cache`.
- Missing/unreadable path → `None`.

- [ ] **Step 5: Extend handler routes**

- `GET /api/cleanup/preview` → `cleanup_preview_fn()`.
- `POST /api/upgrade` keeps existing auth/body validation but calls `upgrade_task_fn` (returns task_id or None).
- `POST /api/uninstall` body `{name, kind, zap?}` → `uninstall_fn`; 400 on invalid.
- `POST /api/cleanup` no body required → `cleanup_fn`.
- Existing install/task routes unchanged.

- [ ] **Step 6: Run all backend tests**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: all PASS.

### Task 2: Frontend shared progress, uninstall, cleanup, size column

**Files:**
- Modify: `brew_desk/index.html`
- Modify: `tests/test_server.py` (static assertions)

**Interfaces:**
- Consumes: task APIs from Task 1.
- Produces: no exports.

- [ ] **Step 1: Update installed-view columns**

Add `占用` column to each package row and render `p.size_mb !== null ? p.size_mb + ' MB' : '—'`. Add `卸载` button per row. For cask, confirmation text explicitly explains normal vs zap; offer a second confirm for zap.

- [ ] **Step 2: Migrate upgrade to progress panel**

- Single-row upgrade button: POST `/api/upgrade` with `{names:[p.name], kind}` → task → shared progress panel.
- “升级全部”: preview list, confirm once, queue formula task then cask task sequentially using the same progress panel; no nested confirm per kind.

- [ ] **Step 3: Add cleanup preview/action**

- Top button `🧹 清理垃圾`: `GET /api/cleanup/preview`, show native `confirm()` with item count/estimated MB/first few lines; on confirm POST `/api/cleanup` → shared progress panel.
- Progress panel title shows operation label.

- [ ] **Step 4: Static safety assertions**

```python
def test_frontend_destructive_actions_have_confirmations(self):
    html = open(server.INDEX_PATH, encoding="utf-8").read()
    self.assertNotIn("innerHTML", html)
    for token in ("/api/uninstall", "/api/cleanup/preview", "深度卸载", "size_mb", "X-Brew-Desk-Token"):
        self.assertIn(token, html)
```

- [ ] **Step 5: Run all tests**

Expected: all PASS.

### Task 3: Rebuild, smoke-test, install

**Files:** modify `~/Applications/Brew Desk.app`.

- [ ] **Step 1: py2app rebuild** (same venv/command as prior plan).
- [ ] **Step 2: read-only smoke**: `/`, `/api/packages` (check `size_mb` key), `/api/cleanup/preview` (JSON), `/api/token`; do NOT invoke uninstall/cleanup/upgrade for real.
- [ ] **Step 3: copy rebuilt bundle into `~/Applications/Brew Desk.app`**.
- [ ] **Step 4: final full test run and ledger**.

## Execution Notes

- No git repository; no commits.
- Do not actually uninstall, clean, or upgrade packages during tests/smoke.
- Keep Chinese UI copy clear about irreversibility.

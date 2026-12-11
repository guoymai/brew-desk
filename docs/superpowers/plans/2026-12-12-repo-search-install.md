# Repo Search and Install Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a browser-visible repository search and install view to Brew Desk, with live installation progress from `brew install`.

**Architecture:** Extend the existing Python stdlib HTTP backend with search and background install-task APIs, then extend the single-file HTML frontend with a second view and a polling progress panel. Reuse the existing CSRF token, origin/Host validation, safe-name checks, and serialized brew write lock.

**Tech Stack:** Python 3.12, `http.server`, `subprocess.Popen`, `threading`, `unittest`, plain HTML/CSS/JS, py2app.

**Spec:** `docs/superpowers/specs/2026-12-12-repo-search-install-design.md`

## Global Constraints

- Only listen on `127.0.0.1`.
- Every brew invocation must set `HOMEBREW_NO_AUTO_UPDATE=1` and `HOMEBREW_NO_ENV_HINTS=1`.
- All POST endpoints require `X-Brew-Desk-Token` and same-origin/Host validation.
- Package names must be non-empty, not start with `-`, and match `^[A-Za-z0-9._@+-]+$`; pass after `--`.
- Formulae/casks must be distinguished by `kind: "formula"|"cask"`.
- Installation must be a real `brew install` / `brew install --cask` to the local machine, only after explicit user confirmation.
- Install tasks must share the existing write-operation lock with upgrades.
- Frontend must render brew output with text nodes only; never use `innerHTML` or equivalent.

## Review Focus

1. **Search query with malformed/overlong input** → return empty results + error field, never invoke brew with unsafe args. Test: `test_search_validates_query` in Task 1.
2. **Install request with option-shaped name or invalid kind** → no task, no subprocess. Test: `test_install_validates_request` in Task 1.
3. **Install and upgrade concurrently** → impossible; both use the same lock. Test: `test_install_uses_write_lock` in Task 1.
4. **Unauthenticated/cross-origin install** → 403, no task, no subprocess. Test: `test_install_requires_token_and_same_origin` in Task 1.
5. **Install output injected into frontend as HTML** → rendered as text; no script nodes. Test: static source assertion in Task 2 plus manual inspection.

---

### Task 1: Backend search and install-task APIs

**Files:**
- Modify: `brew_desk/server.py`
- Modify: `tests/test_server.py`

**Interfaces:**
- Consumes: existing `_brew_env`, `brew_json`, `_safe_get`, `SAFE_NAME`, `CSRF_TOKEN`, `upgrade_lock`, `make_handler`.
- Produces:
  - `search_packages(query: str) -> dict` → `{"results": [{"name", "kind", "installed"}], "error": str | None}`.
  - `start_install(name: str, kind: str) -> dict` → `{"task_id": str, "status": "running"}` or `None` on invalid request.
  - `get_task(task_id: str, since: int = 0) -> dict | None` → `{"status", "output", "returncode", "done", "next_index"}`.
  - Handler routes: `GET /api/search?q=...`, `POST /api/install`, `GET /api/task/<id>`.

- [ ] **Step 1: Write failing search tests**

Add to `tests/test_server.py`:

```python
def test_search_validates_query(self):
    self.assertEqual(server.search_packages(""), {"results": [], "error": "invalid query"})
    self.assertEqual(server.search_packages("a" * 101), {"results": [], "error": "invalid query"})
    self.assertEqual(server.search_packages("bad;name"), {"results": [], "error": "invalid query"})

def test_search_merges_formula_and_cask_results(self):
    installed = {"formulae": [{"name": "gh"}], "casks": [{"token": "visual-studio-code"}]}
    formula = {"formulae": ["gh", "ripgrep"], "casks": []}
    cask = {"formulae": [], "casks": ["visual-studio-code"]}
    with mock.patch.object(server, "brew_json", side_effect=[installed, formula, cask]):
        payload = server.search_packages("test")
    self.assertIn({"name": "ripgrep", "kind": "formula", "installed": False}, payload["results"])
    self.assertIn({"name": "visual-studio-code", "kind": "cask", "installed": True}, payload["results"])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: FAIL with `AttributeError: module 'server' has no attribute 'search_packages'`.

- [ ] **Step 3: Implement search in `brew_desk/server.py`**

- Validate query: `0 < len(query) <= 100` and matches `^[A-Za-z0-9._@+ -]+$` (space allowed for multi-word search).
- Call `brew list --json --versions` for installed names; on failure use empty set.
- Call `brew search --json <query>` and `brew search --cask --json <query>`; each returns a dict with `formulae`/`casks` arrays of strings.
- Merge results, deduplicate by `(kind, name)`, set `installed`.
- On brew failure return `{"results": [], "error": str(exc)}`.

- [ ] **Step 4: Write failing install/task tests**

```python
def test_install_validates_request(self):
    with mock.patch("subprocess.Popen") as popen:
        self.assertIsNone(server.start_install("--force", "formula"))
        self.assertIsNone(server.start_install("gh", "bogus"))
        self.assertIsNone(server.start_install("", "formula"))
        self.assertEqual(popen.call_count, 0)

def test_install_creates_task_and_runs_correct_argv(self):
    fake = mock.MagicMock()
    fake.stdout = iter(["==> Downloading\n", "==> Pouring\n"])
    fake.wait.return_value = 0
    with mock.patch("subprocess.Popen", return_value=fake) as popen:
        task = server.start_install("ripgrep", "formula")
    self.assertEqual(task["status"], "running")
    argv = popen.call_args.args[0]
    self.assertEqual(argv[1:], ["install", "--formula", "--", "ripgrep"])

def test_install_uses_write_lock(self):
    sentinel = threading.Lock(); sentinel.acquire()
    with mock.patch.object(server, "upgrade_lock", sentinel):
        with mock.patch("subprocess.Popen") as popen:
            t = threading.Thread(target=server.start_install, args=("a", "formula"))
            t.start(); time.sleep(0.1)
            self.assertEqual(popen.call_count, 0)
            sentinel.release(); t.join(timeout=2)
    self.assertEqual(popen.call_count, 1)

def test_task_polling_incremental_output(self):
    tid = "test-task"
    server._tasks[tid] = {"status": "running", "output": ["a\n", "b\n"], "returncode": None, "done": False, "lock": threading.Lock()}
    payload = server.get_task(tid, since=1)
    self.assertEqual(payload["output"], "b\n")
    self.assertEqual(payload["next_index"], 2)
    self.assertFalse(payload["done"])
```

- [ ] **Step 5: Run tests to verify they fail**

Same command as Step 2.
Expected: FAIL for missing `start_install` / `get_task` / `_tasks`.

- [ ] **Step 6: Implement install task manager**

In `brew_desk/server.py`:
- `_tasks: dict[str, dict]` guarded by `_tasks_lock`.
- Task record fields: `status`, `output: list[str]`, `returncode`, `done`, `created_at`, `lock`.
- `start_install`: validate; create task ID with `uuid.uuid4().hex`; spawn daemon thread that acquires `upgrade_lock`, runs `subprocess.Popen([BREW, "install", flag, "--", name], stdout=PIPE, stderr=STDOUT, text=True, bufsize=1, env=_brew_env())`, reads lines into task output under record lock, sets `status`/`returncode`/`done` on completion. Return `{"task_id", "status"}`.
- `get_task`: look up task, return new lines from `since`, `next_index`, status, returncode, done. Return `None` if missing. Keep at most 200 KB of output per task.
- Add lazy cleanup: on each `start_install`, remove tasks older than 1 hour.

- [ ] **Step 7: Add handler route tests and implement routes**

```python
def test_search_and_install_api_routes(self):
    handler = server.make_handler(
        lambda: {"packages": []},
        lambda names, kind: {"ok": True, "output": "", "returncode": 0},
        search_fn=lambda q: {"results": [], "error": None},
        install_fn=lambda name, kind: {"task_id": "t1", "status": "running"},
        task_fn=lambda tid, since=0: {"status": "running", "output": "", "returncode": None, "done": False, "next_index": 0},
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_port}/api/search?q=gh") as r:
            self.assertEqual(json.load(r)["results"], [])
        req = urllib.request.Request(
            f"http://127.0.0.1:{httpd.server_port}/api/install",
            data=json.dumps({"name": "gh", "kind": "formula"}).encode(),
            headers={"Content-Type": "application/json", "X-Brew-Desk-Token": server.CSRF_TOKEN},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            self.assertEqual(json.load(r)["task_id"], "t1")
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_port}/api/task/t1") as r:
            self.assertEqual(json.load(r)["status"], "running")
    finally:
        httpd.shutdown(); httpd.server_close()
```

Extend `make_handler` signature with optional dependencies at the end (`search_fn=search_packages`, `install_fn=start_install`, `task_fn=get_task`) so existing tests continue to work.
- `GET /api/search`: URL-decode `q`, call `search_fn`, return JSON.
- `POST /api/install`: same token + origin + body validation as `/api/upgrade`; call `install_fn`; return 400 for `None`.
- `GET /api/task/<id>`: parse id; call `task_fn(id, since)`; 404 if missing.

- [ ] **Step 8: Add auth tests for install**

```python
def test_install_requires_token_and_same_origin(self):
    calls = []
    handler = server.make_handler(
        lambda: {"packages": []},
        lambda names, kind: {"ok": True, "output": "", "returncode": 0},
        search_fn=lambda q: {"results": [], "error": None},
        install_fn=lambda name, kind: calls.append((name, kind)) or {"task_id": "t1", "status": "running"},
        task_fn=lambda tid, since=0: None,
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}/api/install"
    body = json.dumps({"name": "gh", "kind": "formula"}).encode()
    try:
        req = urllib.request.Request(base, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 403)
        req = urllib.request.Request(base, data=body, headers={"Content-Type": "application/json", "X-Brew-Desk-Token": server.CSRF_TOKEN, "Origin": "http://evil.example"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 403)
        self.assertEqual(calls, [])
    finally:
        httpd.shutdown(); httpd.server_close()
```

Implement or confirm existing auth helpers apply to `/api/install`.

- [ ] **Step 9: Run all backend tests**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: all PASS.

### Task 2: Frontend search and progress views

**Files:**
- Modify: `brew_desk/index.html`
- Modify: `tests/test_server.py` (static assertions)

**Interfaces:**
- Consumes: `/api/search`, `/api/install`, `/api/task/<id>` from Task 1.
- Produces: no exports; bundled by Task 3.

- [ ] **Step 1: Add view switching and search UI structure**

Modify `brew_desk/index.html`:
- Add a view switcher in the header: `[已安装] [仓库搜索]`.
- Add a `<section id="installedView">` wrapping the existing counts/toolbar/list/output, and `<section id="searchView" hidden>` containing search input, type filter, results list, and progress panel.
- Keep existing installed-view behavior unchanged.

- [ ] **Step 2: Implement search behavior**

- Debounce search input 300ms; call `GET /api/search?q=` with encoded query.
- Render results with `textContent`/`createElement`: name, kind badge, installed marker, install button (disabled if installed).
- Type filter buttons: all/formula/cask.
- Show brew error banner in search view if payload has `error`.

- [ ] **Step 3: Implement install task polling and progress panel**

- Click install: `confirm()`, POST `/api/install` with token header, then start polling `GET /api/task/<id>?since=<nextIndex>` every 500ms.
- Append returned `output` text to a `<pre>` via `textContent`; update status badge and return code.
- On `done`, stop polling, enable buttons, refresh installed counts via `GET /api/packages`.
- Disable all install buttons while a task is running (single global task).
- On page reload, no task recovery needed (accepted limitation).

- [ ] **Step 4: Add static frontend safety assertions**

Add to `tests/test_server.py`:

```python
def test_frontend_search_install_uses_token_and_no_inner_html(self):
    html = open(server.INDEX_PATH, encoding="utf-8").read()
    self.assertNotIn("innerHTML", html)
    self.assertIn("X-Brew-Desk-Token", html)
    self.assertIn("/api/install", html)
    self.assertIn("/api/task/", html)
```

- [ ] **Step 5: Run all tests**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: all PASS.

### Task 3: Rebuild, smoke-test, and install the app

**Files:**
- Modify: `~/Applications/Brew Desk.app` (by copying rebuilt bundle)

**Interfaces:**
- Consumes: TodoTasks 1-2 implementation.
- Produces: updated installed app.

- [ ] **Step 1: Rebuild with py2app**

```bash
VENV="/Users/ymguo/Library/Application Support/Claude/scratch-workspaces/c46bd1eb-fbbf-4e5a-9bb3-5ebe8521eb54/e0e877d3-8475-44a1-a501-4fc431b085ab/scratch-2026-12-11-288479/.venv"
cd "/Users/ymguo/Library/Application Support/Claude/scratch-workspaces/c46bd1eb-fbbf-4e5a-9bb3-5ebe8521eb54/e0e877d3-8475-44a1-a501-4fc431b085ab/scratch-2026-12-11-288479/brew_desk"
"$VENV/bin/python" setup.py py2app
```
Expected: `dist/Brew Desk.app` rebuilt.

- [ ] **Step 2: Smoke-test read-only endpoints**

Start app binary directly, poll log for URL, then:
```bash
curl -fsS "$URL/api/search?q=gh" | python3 -m json.tool | head -20
curl -fsS "$URL/api/token"
curl -fsS -o /dev/null -w "index:%{http_code}\n" "$URL/"
```
Expected: search returns JSON with results array, token returns token, index 200. Do NOT invoke `/api/install` in smoke test.

- [ ] **Step 3: Copy rebuilt bundle into installed app**

```bash
SRC=".../brew_desk/dist/Brew Desk.app"
DEST="$HOME/Applications/Brew Desk.app"
cp -R "$SRC/Contents/Resources/" "$DEST/Contents/Resources/"
cp -R "$SRC/Contents/MacOS/" "$DEST/Contents/MacOS/"
```
Expected: installed bundle contains `/api/install` in `Resources/index.html`.

- [ ] **Step 4: Final verification**

Run full test suite again and confirm installed app size and token header string. Record results in ledger.

## Execution Notes

- No git repository; no commits.
- Do not actually install packages during tests/smoke; mock `subprocess.Popen`.
- Keep all UI copy in Chinese where the existing UI uses Chinese.

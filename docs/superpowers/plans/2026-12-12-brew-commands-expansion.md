# Brew Commands Expansion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add high-value Homebrew operations to Brew Desk in sensible places: update index, pin/unpin, leaves filter, package detail drawer, autoremove, doctor/config diagnostics, services, and reinstall.

**Architecture:** Extend the existing Python stdlib backend with read-only command endpoints and task-based write endpoints, then extend the single-file HTML UI with new views, filters, drawer, buttons, and static safety tests. Reuse token/origin checks, UTF-8 subprocess decoding, validated argv, write lock, task manager, and floating task window.

**Tech Stack:** Python 3.12 stdlib, `subprocess`, `http.server`, `unittest`, plain HTML/CSS/JS, py2app.

**Spec:** `docs/superpowers/specs/2026-12-12-brew-commands-expansion-design.md`

## Global Constraints

- Only listen on `127.0.0.1`.
- Every brew invocation uses `_brew_env()` and explicit UTF-8 decoding with `errors="replace"`.
- Every POST requires `X-Brew-Desk-Token` and same-origin/Host validation.
- All write tasks share `upgrade_lock` and use the existing task manager + floating task window.
- Package/service names must be non-empty, not start with `-`, and match `^[A-Za-z0-9._@+-]+$`; pass after `--`.
- `brew doctor` non-zero exit is "warnings found", not an API error.
- Frontend renders command output with text nodes only; no `innerHTML`, `confirm(`, or `alert(`.
- No git repository; no commits.

## Review Focus

1. **Unsafe package/service/action input** → invalid names/actions are rejected before subprocess/task creation. Test: `test_write_validation_rejects_unsafe_input` in Task 2.
2. **Read-only commands must not mutate** → doctor/config/detail/autoremove preview/services/leaves use read-only argv. Tests in Task 1.
3. **doctor warnings** → non-zero return code returns output + returncode, not `error`. Test: `test_doctor_nonzero_is_warning`.
4. **leaf enrichment failure nonfatal** → `brew leaves` failure does not break `/api/packages`. Test: `test_leaf_failure_is_nonfatal`.
5. **all write endpoints authenticated** → update/pin/autoremove/service/reinstall reject missing token/cross-origin. Test: `test_all_new_write_routes_require_auth` in Task 2.

---

### Task 1: Backend read-only APIs and package leaf field

**Files:**
- Modify: `brew_desk/server.py`
- Modify: `tests/test_server.py`

**Interfaces:**
- Consumes: `_brew_env`, `brew_json`, `SAFE_NAME`, `build_packages`, `make_handler`.
- Produces:
  - `build_packages()` includes `leaf: bool` per formula.
  - `package_detail(name: str, kind: str) -> dict` → `{deps: list[str], dependents: list[str], log: str, error: str|None}`.
  - `autoremove_preview() -> dict` → `{lines: list[str], item_count: int, error: str|None}`.
  - `doctor_report() -> dict` → `{output: str, returncode: int, error: str|None}`.
  - `config_report() -> dict` → `{output: str, error: str|None}`.
  - `services_list() -> dict` → `{services: list[dict], error: str|None}`.
  - Handler GET routes: `/api/package-detail?name=&kind=`, `/api/autoremove/preview`, `/api/doctor`, `/api/config`, `/api/services`.

- [ ] **Step 1: Write failing tests**

Append to `tests/test_server.py`:

```python
class BrewCommandsReadTests(unittest.TestCase):
    def test_leaf_failure_is_nonfatal(self):
        with mock.patch.object(server, "brew_json", side_effect=[
            {"formulae": [{"name": "gh", "versions": ["1"], "linked_version": "1"}], "casks": []},
            {"formulae": [], "casks": []},
            {"formulae": [], "casks": []},
        ]):
            with mock.patch("subprocess.run", side_effect=OSError("no leaves")):
                payload = server.build_packages()
        self.assertFalse(payload["packages"][0]["leaf"])

    def test_package_detail_runs_readonly_commands(self):
        results = [
            type("R", (), {"returncode": 0, "stdout": "ca-certificates\nm4\n", "stderr": ""})(),
            type("R", (), {"returncode": 0, "stdout": "gh\n", "stderr": ""})(),
            type("R", (), {"returncode": 0, "stdout": "abc123 Update gh\n", "stderr": ""})(),
        ]
        with mock.patch("subprocess.run", side_effect=results) as run:
            detail = server.package_detail("gh", "formula")
        self.assertEqual(detail["deps"], ["ca-certificates", "m4"])
        self.assertEqual(detail["dependents"], ["gh"])
        self.assertIn("Update gh", detail["log"])
        argv = [c.args[0][1:] for c in run.call_args_list]
        self.assertIn(["deps", "--installed", "--direct", "--formula", "--", "gh"], argv)
        self.assertIn(["uses", "--installed", "--formula", "--", "gh"], argv)

    def test_autoremove_preview_parses(self):
        result = type("R", (), {"returncode": 0, "stdout": "Would uninstall unused formula a\nWould uninstall unused formula b\n", "stderr": ""})()
        with mock.patch("subprocess.run", return_value=result):
            payload = server.autoremove_preview()
        self.assertEqual(payload["item_count"], 2)
        self.assertEqual(len(payload["lines"]), 2)

    def test_doctor_nonzero_is_warning(self):
        result = type("R", (), {"returncode": 1, "stdout": "Warning: something\n", "stderr": ""})()
        with mock.patch("subprocess.run", return_value=result):
            payload = server.doctor_report()
        self.assertIsNone(payload["error"])
        self.assertEqual(payload["returncode"], 1)
        self.assertIn("Warning", payload["output"])

    def test_services_list_parses_empty_list(self):
        result = type("R", (), {"returncode": 0, "stdout": "[]", "stderr": ""})()
        with mock.patch("subprocess.run", return_value=result):
            payload = server.services_list()
        self.assertEqual(payload["services"], [])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `/opt/homebrew/bin/python3.12 -m unittest tests.test_server.BrewCommandsReadTests -v`
Expected: FAIL with missing functions/fields.

- [ ] **Step 3: Implement read-only helpers**

In `brew_desk/server.py`:
- Add `_run_text(args, timeout=60) -> subprocess.CompletedProcess` with `_brew_env()` and UTF-8 replace.
- `build_packages`: after merge, call `_run_text([BREW, "leaves", "--installed-on-request"])`; build `leaf_names`; set `leaf = kind == "formula" and name in leaf_names`; failure → all false.
- `package_detail`: validate name/kind; run `brew deps --installed --direct --formula -- <name>`, `brew uses --installed --formula -- <name>`, `brew log --oneline -n 8 --formula -- <name>`; return parsed lines/text.
- `autoremove_preview`: `brew autoremove --dry-run`; collect non-empty lines.
- `doctor_report`: `brew doctor`; capture output + returncode; non-zero not error unless OSError/timeout.
- `config_report`: `brew config`; capture output.
- `services_list`: `brew services list --json`; parse JSON list; tolerate empty list and dict shape.

- [ ] **Step 4: Extend handler GET routes**

Add optional dependencies to `make_handler` at the end so existing tests keep working:
`detail_fn=package_detail`, `autoremove_preview_fn=autoremove_preview`, `doctor_fn=doctor_report`, `config_fn=config_report`, `services_fn=services_list`.

Routes:
- `/api/package-detail?name=&kind=` → 400 on invalid input, JSON otherwise.
- `/api/autoremove/preview`, `/api/doctor`, `/api/config`, `/api/services` → JSON.

- [ ] **Step 5: Run backend tests**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: all PASS.

### Task 2: Backend write task endpoints

**Files:**
- Modify: `brew_desk/server.py`
- Modify: `tests/test_server.py`

**Interfaces:**
- Consumes: `_start_process_task`, `SAFE_NAME`, `upgrade_lock`, auth helpers in `make_handler`.
- Produces:
  - `start_update() -> dict`
  - `start_pin(name: str, kind: str, pinned: bool) -> dict | None`
  - `start_autoremove() -> dict`
  - `start_service(name: str, action: str) -> dict | None`
  - `start_reinstall(name: str, kind: str) -> dict | None`
  - POST routes: `/api/update`, `/api/pin`, `/api/autoremove`, `/api/service`, `/api/reinstall`.

- [ ] **Step 1: Write failing tests**

```python
class BrewCommandsWriteTests(unittest.TestCase):
    def test_write_validation_rejects_unsafe_input(self):
        self.assertIsNone(server.start_pin("--force", "formula", True))
        self.assertIsNone(server.start_service("x;rm", "start"))
        self.assertIsNone(server.start_service("nginx", "bogus"))
        self.assertIsNone(server.start_reinstall("--zap", "cask"))

    def test_task_argv_static_checks(self):
        for name, expected in [
            ("start_update", ["update"]),
            ("start_autoremove", ["autoremove"]),
        ]:
            fn = getattr(server, name)
            self.assertTrue(callable(fn))
        # Full argv is exercised via source assertion to avoid background-thread races.
        with open(server.__file__, encoding="utf-8") as f:
            source = f.read()
        self.assertIn('"pin", "--formula"', source)
        self.assertIn('"unpin", "--formula"', source)
        self.assertIn('"services", action', source)
        self.assertIn('"reinstall", flag', source)

    def test_all_new_write_routes_require_auth(self):
        handler = server.make_handler(
            lambda: {"packages": []},
            lambda names, kind: {"ok": True, "output": "", "returncode": 0},
            search_fn=lambda q: {"results": [], "error": None},
            install_fn=lambda n, k: {"task_id": "i", "status": "running"},
            task_fn=lambda tid, since=0: None,
            upgrade_task_fn=lambda n, k: {"task_id": "u", "status": "running"},
            uninstall_fn=lambda n, k, zap=False: {"task_id": "d", "status": "running"},
            cleanup_preview_fn=lambda: {"lines": [], "item_count": 0, "estimated_mb": 0, "error": None},
            cleanup_fn=lambda: {"task_id": "c", "status": "running"},
            update_fn=lambda: {"task_id": "up", "status": "running"},
            pin_fn=lambda n, k, p: {"task_id": "p", "status": "running"},
            autoremove_fn=lambda: {"task_id": "a", "status": "running"},
            service_fn=lambda n, a: {"task_id": "s", "status": "running"},
            reinstall_fn=lambda n, k: {"task_id": "r", "status": "running"},
        )
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        bodies = {
            "/api/update": b"{}",
            "/api/pin": json.dumps({"name": "gh", "kind": "formula", "pinned": True}).encode(),
            "/api/autoremove": b"{}",
            "/api/service": json.dumps({"name": "nginx", "action": "start"}).encode(),
            "/api/reinstall": json.dumps({"name": "gh", "kind": "formula"}).encode(),
        }
        try:
            for path, body in bodies.items():
                req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}", data=body, headers={"Content-Type": "application/json"}, method="POST")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req)
                self.assertEqual(cm.exception.code, 403)
        finally:
            httpd.shutdown(); httpd.server_close()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `/opt/homebrew/bin/python3.12 -m unittest tests.test_server.BrewCommandsWriteTests -v`
Expected: FAIL with missing functions/keywords.

- [ ] **Step 3: Implement write helpers**

- `start_update`: `_start_process_task([BREW, "update"])`.
- `start_pin`: validate name/kind; `pinned` bool; argv `brew pin/unpin --formula -- name`.
- `start_autoremove`: `_start_process_task([BREW, "autoremove"])`.
- `start_service`: validate name and action in start/stop/restart; argv `brew services <action> -- name`.
- `start_reinstall`: validate name/kind; flag `--formula/--cask`; argv `brew reinstall <flag> -- name`.

- [ ] **Step 4: Extend POST routes**

Add optional deps at end of `make_handler`: `update_fn`, `pin_fn`, `autoremove_fn`, `service_fn`, `reinstall_fn`.
Allow the five new routes under the existing token/origin gate; validate body types; return 400 on invalid request; return task JSON otherwise.

- [ ] **Step 5: Run full suite**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: all PASS.

### Task 3: Frontend views, drawer, and controls

**Files:**
- Modify: `brew_desk/index.html`
- Modify: `tests/test_server.py`

**Interfaces:**
- Consumes: new backend endpoints.
- Produces: UI controls and static assertions.

- [ ] **Step 1: Add static assertions**

```python
class BrewCommandsUITests(unittest.TestCase):
    def test_new_commands_ui_present_and_safe(self):
        html = open(server.INDEX_PATH, encoding="utf-8").read()
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("confirm(", html)
        self.assertNotIn("alert(", html)
        for token in ("更新索引", "自动清理依赖", "顶层安装", "详情抽屉", "/api/package-detail", "/api/autoremove/preview", "/api/doctor", "/api/config", "/api/services", "/api/update", "/api/pin", "/api/service", "/api/reinstall", "诊断", "服务"):
            self.assertIn(token, html)
```

- [ ] **Step 2: Update top bar and views**

- Add buttons: 更新索引、自动清理依赖.
- Extend view switch: 已安装 / 仓库搜索 / 服务 / 诊断.
- Add filter option: 顶层安装.

- [ ] **Step 3: Add detail drawer**

Right-side drawer with close button. Render basic info, deps, dependents, log, and danger/reinstall actions via text nodes. Fetch `/api/package-detail` on open.

- [ ] **Step 4: Wire new actions**

- Update index → confirm modal → POST `/api/update` → floating task window.
- Pin/unpin → confirm modal → POST `/api/pin` → task.
- Reinstall → detail drawer confirm → POST `/api/reinstall` → task.
- Autoremove → preview modal → POST `/api/autoremove` → task.
- Services view → load `/api/services`; empty state; start/stop/restart buttons → POST `/api/service` → task.
- Diagnosis view → load `/api/doctor` and `/api/config`; show text output with refresh.

- [ ] **Step 5: Run full suite**

Expected: all PASS.

### Task 4: Rebuild, smoke test, install

- [ ] py2app rebuild.
- [ ] smoke: `/`, `/api/packages` (leaf exists), `/api/services`, `/api/doctor`, `/api/config`, `/api/autoremove/preview` read-only. Do NOT execute write endpoints.
- [ ] copy bundle into `~/Applications/Brew Desk.app`.
- [ ] final suite and ledger.

## Execution Notes

- If the background design reviewer returns blocking findings before implementation completes, ledger them and incorporate into the nearest task.
- Keep all UI copy Chinese and explicit about irreversibility.
- Do not run real update/pin/autoremove/service/reinstall during tests or smoke.

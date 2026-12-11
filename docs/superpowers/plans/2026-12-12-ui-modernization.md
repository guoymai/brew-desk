# UI Modernization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace native browser dialogs with styled modals, turn task output into a terminal-style panel, and modernize the whole Brew Desk UI with a dark-first console aesthetic.

**Architecture:** All changes are in the single-file `index.html`. Add a reusable promise-based modal component and a shared terminal panel, then rewrite CSS variables and layout. Backend APIs and Python code remain unchanged.

**Tech Stack:** Plain HTML/CSS/JS, Python unittest static source assertions, py2app rebuild.

**Spec:** `docs/superpowers/specs/2026-12-12-ui-modernization-design.md`

## Global Constraints

- Modify only `brew_desk/index.html` for product code; tests may add static assertions.
- No external fonts, CDNs, JS libraries, or network resources.
- Keep all existing API calls and CSRF token behavior.
- Render all brew-derived text via `textContent`; never use `innerHTML` or equivalent.
- Keep both light and dark themes; dark-first.
- Preserve all current functionality: installed list, repo search, install, upgrade, uninstall, cleanup, size, task progress.

## Review Focus

1. **Native dialogs fully removed** → no `confirm(` or `alert(` remains; static test checks this.
2. **Destructive confirmation clarity** → cask uninstall is one modal with explicit `--zap` checkbox; danger tone and irreversible copy present.
3. **Modal promise resolution on all paths** → Esc, backdrop click, and cancel button resolve false; confirm resolves with optional checkbox value.
4. **No HTML injection via modal/log content** → body text and brew log appended as text nodes; static no-innerHTML assertion remains.
5. **Existing functionality preserved** → token header, API paths, polling, and size display strings still present after rewrite.

---

### Task 1: Static safety tests for the UI rewrite

**Files:**
- Modify: `tests/test_server.py`

**Interfaces:**
- Consumes: `server.INDEX_PATH`.
- Produces: static assertions that fail before UI implementation.

- [ ] **Step 1: Write failing tests**

Append:

```python
class UIModernizationTests(unittest.TestCase):
    def test_native_dialogs_removed_and_modal_present(self):
        with open(server.INDEX_PATH, encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn("confirm(", html)
        self.assertNotIn("alert(", html)
        self.assertIn("showModal", html)
        self.assertIn("modal-backdrop", html)
        self.assertIn("terminal-panel", html)
        self.assertNotIn("innerHTML", html)
        for token in ("X-Brew-Desk-Token", "/api/install", "/api/install".replace("install", "upgrade"), "/api/uninstall", "/api/cleanup/preview", "size_mb", "深度卸载"):
            self.assertIn(token, html)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `/opt/homebrew/bin/python3.12 -m unittest tests.test_server.UIModernizationTests -v`
Expected: FAIL because native dialog calls still present / modal absent.

### Task 2: Rewrite HTML/CSS/JS

**Files:**
- Modify: `brew_desk/index.html`

**Interfaces:**
- Consumes: existing backend endpoints.
- Produces: modern UI with modal/terminal components.

- [ ] **Step 1: Replace CSS with dark-first design system**

Rewrite `<style>` with CSS variables for dark/light, gradient accents, card layout, hero stats, pill filters, table-like rows, terminal panel, modal, animations, responsive breakpoint.

- [ ] **Step 2: Add modal markup and terminal markup**

Add `modal-backdrop` / modal dialog skeleton at end of `<body>`, with title/body/extra/confirm/cancel nodes. Replace progress panel with `terminal-panel` structure: header, status chip, command, elapsed, copy button, `<pre>` log.

- [ ] **Step 3: Implement `showModal` and replace all dialogs**

- `showModal({title, body, tone, confirmText, cancelText, extra}) -> Promise<boolean | object>`.
- Backdrop click / Esc / cancel returns false; confirm returns true or `{ zap: checkbox.checked }` when `extra: 'zap'`.
- Replace all `confirm()` / `alert()` calls with `await showModal(...)`.
- cask uninstall uses one modal with zap checkbox and explanation.

- [ ] **Step 4: Improve terminal log rendering**

- Keep incremental textContent append.
- Add line-level classes for `==>` stage lines and error lines by splitting appended output into lines and creating spans; still no innerHTML.
- Auto-scroll, copy button, elapsed timer, clear button.

- [ ] **Step 5: Run static tests**

Run: `/opt/homebrew/bin/python3.12 -m unittest tests.test_server.UIModernizationTests -v`
Expected: PASS.

- [ ] **Step 6: Run full suite**

Run: `/opt/homebrew/bin/python3.12 -m unittest discover -s tests -v`
Expected: all PASS.

### Task 3: Rebuild, smoke test, install

**Files:** modify installed app.

- [ ] **Step 1: py2app rebuild**
- [ ] **Step 2: smoke test `/`, `/api/packages`, `/api/cleanup/preview` read-only**
- [ ] **Step 3: copy bundle into `~/Applications/Brew Desk.app`**
- [ ] **Step 4: final test run and ledger**

## Execution Notes

- No git repository; no commits.
- Do not run real install/upgrade/uninstall/cleanup during tests.
- Keep UI text Chinese and clear about irreversible actions.

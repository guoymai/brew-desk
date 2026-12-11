import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "brew_desk"))
import json
import subprocess
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

import server


def wait_for(cond, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class BrewJsonTests(unittest.TestCase):
    def test_brew_json_parses_stdout_and_disables_auto_update(self):
        result = subprocess.CompletedProcess([], 0, stdout='{"formulae": []}', stderr="")
        with mock.patch("subprocess.run", return_value=result) as run:
            self.assertEqual(server.brew_json(["list", "--json", "--versions"]), {"formulae": []})
        self.assertEqual(run.call_args.kwargs["env"]["HOMEBREW_NO_AUTO_UPDATE"], "1")

    def test_brew_failure_returns_error_payload(self):
        with mock.patch.object(server, "brew_json", side_effect=server.BrewError("boom")):
            payload = server.build_packages()
        self.assertIsNotNone(payload["error"])
        self.assertEqual(payload["packages"], [])

    def test_merge_prefers_linked_version_and_marks_pinned(self):
        installed = {
            "formulae": [{"name": "x", "versions": ["1.0", "1.1"], "linked_version": "1.0", "pinned_version": "1.0"}],
            "casks": [],
        }
        outdated = {
            "formulae": [{"name": "x", "installed_versions": ["1.0"], "current_version": "2.0", "pinned": True, "pinned_version": "1.0"}],
            "casks": [],
        }
        with mock.patch.object(server, "brew_json", side_effect=[installed, outdated, {"formulae": [], "casks": []}]):
            packages = server.build_packages()["packages"]
        self.assertEqual(packages[0]["installed"], "1.0")
        self.assertTrue(packages[0]["pinned"])
        self.assertFalse(packages[0]["outdated"])


class UpgradeTests(unittest.TestCase):

    def test_upgrade_serialized_by_lock(self):
        # A sentinel lock proves upgrade_packages waits on the module lock
        # before invoking brew, so two concurrent calls cannot overlap.
        sentinel = threading.Lock()
        sentinel.acquire()
        called = []
        with mock.patch.object(server, "upgrade_lock", sentinel):
            with mock.patch("subprocess.run") as run:
                thread = threading.Thread(
                    target=server.upgrade_packages, args=(["a"], "formula")
                )
                thread.start()
                time.sleep(0.1)
                self.assertEqual(run.call_count, 0)
                called.append(True)
                sentinel.release()
                thread.join(timeout=2)
        self.assertTrue(called)
        self.assertEqual(run.call_count, 1)


class HandlerTests(unittest.TestCase):
    def test_api_endpoints(self):
        payload = {"packages": [], "error": None, "generated_at": "t", "brew_version": "7.0.20"}
        handler = server.make_handler(
            lambda: payload,
            lambda names, kind: {"ok": True, "output": "", "returncode": 0},
        )
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_port}/api/packages") as r:
                self.assertEqual(json.load(r), payload)
            req = urllib.request.Request(
                f"http://127.0.0.1:{httpd.server_port}/api/upgrade",
                data=json.dumps({"names": ["gh"], "kind": "formula"}).encode(),
                headers={"Content-Type": "application/json", "X-Brew-Desk-Token": server.CSRF_TOKEN},
                method="POST",
            )
            with urllib.request.urlopen(req) as r:
                self.assertTrue(json.load(r)["task_id"])
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_non_dict_json_body_returns_400(self):
        handler = server.make_handler(
            lambda: {"packages": []},
            lambda names, kind: {"ok": True, "output": "", "returncode": 0},
        )
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{httpd.server_port}/api/upgrade",
                data=b"[1,2]", headers={"Content-Type": "application/json", "X-Brew-Desk-Token": server.CSRF_TOKEN}, method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 400)
        finally:
            httpd.shutdown(); httpd.server_close()

    def test_cross_origin_upgrade_rejected(self):
        calls = []
        handler = server.make_handler(
            lambda: {"packages": []},
            lambda names, kind: calls.append((names, kind)) or {"ok": True, "output": "", "returncode": 0},
        )
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{httpd.server_port}/api/upgrade",
                data=json.dumps({"names": ["gh"], "kind": "formula"}).encode(),
                headers={"Content-Type": "application/json", "Origin": "http://evil.example"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 403)
            self.assertEqual(calls, [])
        finally:
            httpd.shutdown(); httpd.server_close()

    def test_multi_version_uses_optlinked_when_unlinked(self):
        installed = {"formulae": [{"name": "sqlite", "versions": ["3.53.1", "3.54.1"], "linked_version": None, "optlinked_version": "3.54.1", "pinned_version": None}], "casks": []}
        with mock.patch.object(server, "brew_json", side_effect=[installed, {"formulae": [], "casks": []}, {"formulae": [], "casks": []}]):
            packages = server.build_packages()["packages"]
        self.assertEqual(packages[0]["installed"], "3.54.1")

    def test_brew_version_env_disables_auto_update(self):
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout="brew 1.0\n", stderr="")
            server.build_packages()
        self.assertEqual(run.call_args.kwargs["env"]["HOMEBREW_NO_AUTO_UPDATE"], "1")

    def test_html_escapes_brew_metadata(self):
        with open(server.INDEX_PATH, encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn("innerHTML", html)


if __name__ == "__main__":
    unittest.main()


class RepoSearchTests(unittest.TestCase):
    def setUp(self):
        with server._tasks_lock:
            server._tasks.clear()

    def test_search_validates_query(self):
        self.assertEqual(server.search_packages(""), {"results": [], "error": "invalid query"})
        self.assertEqual(server.search_packages("a" * 101), {"results": [], "error": "invalid query"})
        self.assertEqual(server.search_packages("bad;name"), {"results": [], "error": "invalid query"})

    def test_search_merges_formula_and_cask_results(self):
        installed = {"formulae": [{"name": "gh"}], "casks": [{"token": "visual-studio-code"}]}
        formula = type("R", (), {"returncode": 0, "stdout": "gh\nripgrep\n", "stderr": ""})()
        cask = type("R", (), {"returncode": 0, "stdout": "visual-studio-code\n", "stderr": ""})()
        with mock.patch.object(server, "brew_json", return_value=installed):
            with mock.patch("subprocess.run", side_effect=[formula, cask]):
                payload = server.search_packages("test")
        self.assertIn({"name": "ripgrep", "kind": "formula", "installed": False}, payload["results"])
        self.assertIn({"name": "visual-studio-code", "kind": "cask", "installed": True}, payload["results"])

    def test_install_validates_request(self):
        with mock.patch("subprocess.Popen") as popen:
            self.assertIsNone(server.start_install("--force", "formula"))
            self.assertIsNone(server.start_install("gh", "bogus"))
            self.assertIsNone(server.start_install("", "formula"))
            self.assertEqual(popen.call_count, 0)

    def test_task_polling_incremental_output(self):
        tid = "test-task"
        server._tasks[tid] = {"status": "running", "output": ["a\n", "b\n"], "returncode": None, "done": False, "created_at": time.time(), "lock": threading.Lock()}
        payload = server.get_task(tid, since=1)
        self.assertEqual(payload["output"], "b\n")
        self.assertEqual(payload["next_index"], 2)
        self.assertFalse(payload["done"])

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


class FrontendSafetyTests(unittest.TestCase):
    def test_frontend_search_install_uses_token_and_no_inner_html(self):
        with open(server.INDEX_PATH, encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn("innerHTML", html)
        self.assertIn("X-Brew-Desk-Token", html)
        self.assertIn("/api/install", html)
        self.assertIn("/api/task/", html)


class ManagementFeatureTests(unittest.TestCase):
    def setUp(self):
        with server._tasks_lock:
            server._tasks.clear()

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
            with mock.patch.object(server, "brew_json", side_effect=[
                {"formulae": [{"name": "x", "versions": ["1.0"], "linked_version": "1.0"}], "casks": []},
                {"formulae": [], "casks": []},
                {"formulae": [], "casks": []},
            ]):
                payload = server.build_packages()
        self.assertTrue(all(p["size_mb"] is None for p in payload["packages"]))

    def test_frontend_destructive_actions_have_confirmations(self):
        with open(server.INDEX_PATH, encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn("innerHTML", html)
        for token in ("/api/uninstall", "/api/cleanup/preview", "深度卸载", "size_mb", "X-Brew-Desk-Token"):
            self.assertIn(token, html)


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
        for token in ("X-Brew-Desk-Token", "/api/install", "/api/upgrade", "/api/uninstall", "/api/cleanup/preview", "size_mb", "深度卸载"):
            self.assertIn(token, html)


class FloatingTaskWindowTests(unittest.TestCase):
    def test_floating_task_window_markup_present(self):
        with open(server.INDEX_PATH, encoding="utf-8") as f:
            html = f.read()
        self.assertIn("taskWindow", html)
        self.assertIn("taskDock", html)
        self.assertIn("setTaskWindowMode", html)
        self.assertNotIn("confirm(", html)
        self.assertNotIn("alert(", html)
        self.assertNotIn("innerHTML", html)


class UnicodeOutputTests(unittest.TestCase):
    def test_all_brew_subprocess_calls_force_utf8(self):
        with open(server.__file__, encoding="utf-8") as f:
            source = f.read()
        self.assertIn('encoding="utf-8"', source)
        self.assertIn('errors="replace"', source)
        self.assertGreater(source.count('encoding="utf-8"'), 5)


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


class BrewCommandsWriteTests(unittest.TestCase):
    def test_write_validation_rejects_unsafe_input(self):
        self.assertIsNone(server.start_pin("--force", "formula", True))
        self.assertIsNone(server.start_service("x;rm", "start"))
        self.assertIsNone(server.start_service("nginx", "bogus"))
        self.assertIsNone(server.start_reinstall("--zap", "cask"))

    def test_task_argv_source_checks(self):
        with open(server.__file__, encoding="utf-8") as f:
            source = f.read()
        self.assertIn('verb = "pin" if pinned else "unpin"', source)
        self.assertIn('[BREW, "services", action, "--", name]', source)
        self.assertIn('[BREW, "reinstall", flag, "--", name]', source)
        self.assertIn('[BREW, "update"]', source)
        self.assertIn('[BREW, "autoremove"]', source)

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
            detail_fn=lambda n, k: {},
            autoremove_preview_fn=lambda: {"lines": [], "item_count": 0, "error": None},
            doctor_fn=lambda: {"output": "", "returncode": 0, "error": None},
            config_fn=lambda: {"output": "", "error": None},
            services_fn=lambda: {"services": [], "error": None},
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


class BrewCommandsUITests(unittest.TestCase):
    def test_new_commands_ui_present_and_safe(self):
        with open(server.INDEX_PATH, encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("confirm(", html)
        self.assertNotIn("alert(", html)
        for token in ("更新索引", "自动清理依赖", "顶层安装", "详情抽屉", "/api/package-detail", "/api/autoremove/preview", "/api/doctor", "/api/config", "/api/services", "/api/update", "/api/pin", "/api/service", "/api/reinstall", "诊断", "服务"):
            self.assertIn(token, html)


class LoadingFeedbackTests(unittest.TestCase):
    def test_initial_load_shows_feedback(self):
        with open(server.INDEX_PATH, encoding="utf-8") as f:
            html = f.read()
        self.assertIn("正在读取 Homebrew 数据", html)
        self.assertIn("loading-row", html)

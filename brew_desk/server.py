"""Brew Desk backend: brew JSON aggregation and localhost HTTP API."""
from __future__ import annotations

import json
import uuid
import os
import re
import shutil
import sys
import secrets
import time as time_module
import subprocess
import urllib.error
import urllib.parse
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

BREW = shutil.which("brew") or "/opt/homebrew/bin/brew"
def _resource_path(name: str) -> Path:
    """Find a bundled resource both in source runs and inside the .app bundle."""
    candidates = [
        Path(__file__).with_name(name),
        Path(__file__).parent.parent / name,
        Path(sys.executable).parent.parent / "Resources" / name,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


INDEX_PATH = _resource_path("index.html")
CSRF_TOKEN = secrets.token_urlsafe(32)
SAFE_NAME = re.compile(r"^[A-Za-z0-9._@+-]+$")
upgrade_lock = threading.Lock()
_tasks: dict[str, dict] = {}
_tasks_lock = threading.Lock()
SEARCH_QUERY = re.compile(r"^[A-Za-z0-9._@+ -]+$")
_size_cache: dict[str, tuple[float, float]] = {}
_SIZE_CACHE_TTL = 300
_SIZE_RE = re.compile(r"([\d.]+)\s*(B|KB|MB|GB)", re.IGNORECASE)


class BrewError(RuntimeError):
    pass


def _brew_env() -> dict:
    return {**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ENV_HINTS": "1"}


def brew_json(args: list[str], timeout: int = 60) -> dict:
    env = _brew_env()
    try:
        result = subprocess.run(
            [BREW, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BrewError(str(exc)) from exc
    if result.returncode != 0:
        raise BrewError((result.stderr or result.stdout).strip() or f"brew exited {result.returncode}")
    try:
        data = json.loads(result.stdout)
    except (json.JSONDecodeError, ValueError) as exc:
        raise BrewError(f"invalid brew JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise BrewError("brew JSON was not an object")
    return data


def _safe_get(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else default


def _run_text(args: list[str], timeout: int = 60):
    """Run a read-only brew command and decode output safely."""
    return subprocess.run(
        [BREW, *args], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout, env=_brew_env(),
    )


def _size_mb(kind: str, name: str, version: str) -> float | None:
    """Approximate installed footprint in MB, cached for five minutes."""
    if not name or not version:
        return None
    base = "/opt/homebrew/Cellar" if kind == "formula" else "/opt/homebrew/Caskroom"
    path = os.path.join(base, name, version)
    now = time_module.time()
    cached = _size_cache.get(path)
    if cached and now - cached[0] < _SIZE_CACHE_TTL:
        return None if cached[1] < 0 else cached[1]
    if not os.path.isdir(path):
        _size_cache[path] = (now, -1.0)
        return None
    total = 0
    checked = 0
    try:
        for root, dirs, files in os.walk(path):
            for entry in dirs + files:
                checked += 1
                if checked > 50000:
                    break
                full = os.path.join(root, entry)
                try:
                    total += os.lstat(full).st_blocks * 512
                except OSError:
                    continue
    except OSError:
        _size_cache[path] = (now, -1.0)
        return None
    value = round(total / (1024 * 1024), 1)
    _size_cache[path] = (now, value)
    return value


def build_packages() -> dict:
    try:
        brew_version = subprocess.run(
            [BREW, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, env=_brew_env()
        ).stdout.strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        brew_version = "unknown"

    try:
        installed = brew_json(["list", "--json", "--versions"])
        outdated = brew_json(["outdated", "--json=v2"])
    except BrewError as exc:
        return {
            "packages": [],
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "brew_version": brew_version,
            "error": str(exc),
        }

    outdated_map = {}
    for kind, field in (("formula", "formulae"), ("cask", "casks")):
        for entry in outdated.get(field) or []:
            name = _safe_get(entry, "name")
            if name:
                outdated_map[(kind, name)] = entry

    packages = []
    for kind, field in (("formula", "formulae"), ("cask", "casks")):
        for entry in installed.get(field) or []:
            name = _safe_get(entry, "name") or _safe_get(entry, "token")
            if not name:
                continue
            versions = _safe_get(entry, "versions") or []
            installed_version = (
                _safe_get(entry, "linked_version")
                or _safe_get(entry, "optlinked_version")
                or (max(versions) if versions else "")
            )
            pinned_version = _safe_get(entry, "pinned_version")
            out = outdated_map.get((kind, name))
            pinned = bool(_safe_get(out, "pinned", False)) if out else bool(pinned_version)
            latest = _safe_get(out, "current_version") if out else None
            packages.append({
                "name": name,
                "kind": kind,
                "installed": installed_version,
                "latest": latest,
                "outdated": bool(out) and not pinned,
                "pinned": pinned,
                "desc": "",
                "homepage": "",
                "size_mb": _size_mb(kind, name, installed_version),
                "leaf": False,
            })

    # Enrich with metadata in batches; a failure here is non-fatal.
    names = [p["name"] for p in packages if p["kind"] == "formula"][:200]
    for i in range(0, len(names), 20):
        try:
            info = brew_json(["info", "--json=v2", *names[i:i + 20]], timeout=90)
        except BrewError:
            continue
        meta = {_safe_get(e, "name"): e for e in info.get("formulae") or []}
        for pkg in packages:
            if pkg["kind"] != "formula":
                continue
            entry = meta.get(pkg["name"])
            if not entry:
                continue
            pkg["desc"] = _safe_get(entry, "desc") or ""
            pkg["homepage"] = _safe_get(entry, "homepage") or ""
            if not pkg["latest"]:
                stable = _safe_get(_safe_get(entry, "versions"), "stable")
                if stable and stable != "HEAD":
                    pkg["latest"] = stable

    # Mark user-requested formulae that are not dependencies of other installed packages.
    try:
        leaves = _run_text(["leaves", "--installed-on-request"], timeout=60)
        if leaves.returncode == 0:
            leaf_names = {line.strip() for line in leaves.stdout.splitlines() if line.strip()}
            for pkg in packages:
                if pkg["kind"] == "formula" and pkg["name"] in leaf_names:
                    pkg["leaf"] = True
    except (OSError, subprocess.TimeoutExpired):
        pass

    packages.sort(key=lambda p: (not p["outdated"], p["kind"], p["name"].lower()))
    return {
        "packages": packages,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "brew_version": brew_version,
        "error": None,
    }


def upgrade_packages(names: list[str], kind: str) -> dict:
    if kind not in ("formula", "cask") or not isinstance(names, list) or not names:
        return {"ok": False, "output": "invalid request", "returncode": -1}
    if not all(
        isinstance(n, str) and n and not n.startswith("-") and SAFE_NAME.match(n)
        for n in names
    ):
        return {"ok": False, "output": "invalid package name", "returncode": -1}
    env = _brew_env()
    args = [BREW, "upgrade"] + (["--cask"] if kind == "cask" else ["--formula"]) + ["--"] + names
    with upgrade_lock:
        try:
            result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, env=env)
            output = ((result.stdout or "") + (result.stderr or ""))[-20000:]
            return {"ok": result.returncode == 0, "output": output, "returncode": result.returncode}
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "output": str(exc), "returncode": -1}



def search_packages(query: str) -> dict:
    if not isinstance(query, str) or not query or len(query) > 100 or not SEARCH_QUERY.match(query):
        return {"results": [], "error": "invalid query"}
    try:
        try:
            installed = brew_json(["list", "--json", "--versions"], timeout=60)
        except BrewError:
            installed = {"formulae": [], "casks": []}
        installed_names = set()
        for kind, field in (("formula", "formulae"), ("cask", "casks")):
            for entry in installed.get(field) or []:
                name = _safe_get(entry, "name") or _safe_get(entry, "token")
                if name:
                    installed_names.add((kind, name))
        results = []
        seen = set()
        for kind, args in (
            ("formula", ["search", "--formula", query]),
            ("cask", ["search", "--cask", query]),
        ):
            proc = subprocess.run(
                [BREW, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=_brew_env()
            )
            if proc.returncode != 0:
                raise BrewError((proc.stderr or proc.stdout).strip() or "brew search failed")
            for line in proc.stdout.splitlines():
                value = line.strip()
                if not value or "/" in value:
                    continue
                key = (kind, value)
                if key in seen:
                    continue
                seen.add(key)
                results.append({"name": value, "kind": kind, "installed": key in installed_names})
        return {"results": results, "error": None}
    except (BrewError, OSError, subprocess.TimeoutExpired) as exc:
        return {"results": [], "error": str(exc)}


def _cleanup_tasks():
    cutoff = __import__("time").time() - 3600
    with _tasks_lock:
        for tid in [k for k, v in _tasks.items() if v.get("created_at", 0) < cutoff]:
            _tasks.pop(tid, None)


def _start_process_task(argv: list[str], popen_factory: Callable = subprocess.Popen) -> dict:
    """Create a background task that runs one brew argv under the write lock."""
    _cleanup_tasks()
    task_id = uuid.uuid4().hex
    task = {
        "status": "running",
        "output": [],
        "returncode": None,
        "done": False,
        "created_at": time_module.time(),
        "lock": threading.Lock(),
    }
    with _tasks_lock:
        _tasks[task_id] = task

    def run(locked_task=task, locked_argv=argv):
        task = locked_task
        try:
            with upgrade_lock:
                proc = popen_factory(
                    locked_argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1, env=_brew_env(),
                )
                for line in proc.stdout:
                    with task["lock"]:
                        task["output"].append(line)
                        joined = "".join(task["output"])
                        if len(joined) > 200000:
                            task["output"] = [joined[-200000:]]
                code = proc.wait()
            with task["lock"]:
                task["returncode"] = code
                task["status"] = "success" if code == 0 else "failed"
                task["done"] = True
        except Exception as exc:
            with task["lock"]:
                task["output"].append(f"error: {exc}\n")
                task["returncode"] = -1
                task["status"] = "failed"
                task["done"] = True

    threading.Thread(target=run, daemon=True).start()
    return {"task_id": task_id, "status": "running"}


def start_install(name: str, kind: str) -> dict | None:
    if kind not in ("formula", "cask") or not isinstance(name, str) or not name:
        return None
    if name.startswith("-") or not SAFE_NAME.match(name):
        return None
    flag = "--cask" if kind == "cask" else "--formula"
    return _start_process_task([BREW, "install", flag, "--", name])


def start_upgrade(names: list[str], kind: str) -> dict | None:
    if kind not in ("formula", "cask") or not isinstance(names, list) or not names:
        return None
    if not all(isinstance(n, str) and n and not n.startswith("-") and SAFE_NAME.match(n) for n in names):
        return None
    flag = "--cask" if kind == "cask" else "--formula"
    return _start_process_task([BREW, "upgrade", flag, "--", *names])


def start_uninstall(name: str, kind: str, zap: bool = False) -> dict | None:
    if kind not in ("formula", "cask") or not isinstance(name, str) or not name:
        return None
    if name.startswith("-") or not SAFE_NAME.match(name):
        return None
    args = [BREW, "uninstall", "--cask" if kind == "cask" else "--formula"]
    if zap:
        if kind != "cask":
            return None
        args.append("--zap")
    args.extend(["--", name])
    return _start_process_task(args)


def start_cleanup() -> dict:
    return _start_process_task([BREW, "cleanup"])


def cleanup_preview() -> dict:
    try:
        result = subprocess.run(
            [BREW, "cleanup", "-n"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=_brew_env()
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"lines": [], "item_count": 0, "estimated_mb": 0.0, "error": str(exc)}
    if result.returncode != 0:
        return {
            "lines": [], "item_count": 0, "estimated_mb": 0.0,
            "error": (result.stderr or result.stdout).strip() or "brew cleanup failed",
        }
    lines = [line for line in result.stdout.splitlines() if line.startswith("Would remove:")]
    total = 0.0
    for line in lines:
        match = _SIZE_RE.search(line)
        if not match:
            continue
        value = float(match.group(1))
        unit = match.group(2).upper()
        factor = {"B": 1 / (1024 * 1024), "KB": 1 / 1024, "MB": 1, "GB": 1024}[unit]
        total += value * factor
    return {
        "lines": lines[:50],
        "item_count": len(lines),
        "estimated_mb": round(total, 1),
        "error": None,
    }


def get_task(task_id: str, since: int = 0) -> dict | None:
    with _tasks_lock:
        task = _tasks.get(task_id)
    if task is None:
        return None
    with task["lock"]:
        lines = task["output"][since:]
        return {
            "status": task["status"],
            "output": "".join(lines),
            "returncode": task["returncode"],
            "done": task["done"],
            "next_index": len(task["output"]),
        }



def _valid_name(name: str) -> bool:
    return isinstance(name, str) and bool(name) and not name.startswith("-") and bool(SAFE_NAME.match(name))


def package_detail(name: str, kind: str) -> dict:
    if not _valid_name(name) or kind not in ("formula", "cask"):
        return {"deps": [], "dependents": [], "log": "", "error": "invalid request"}
    flag = "--formula" if kind == "formula" else "--cask"
    try:
        deps = _run_text(["deps", "--installed", "--direct", flag, "--", name])
        uses = _run_text(["uses", "--installed", flag, "--", name])
        log = _run_text(["log", "--oneline", "-n", "8", flag, "--", name])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"deps": [], "dependents": [], "log": "", "error": str(exc)}
    def clean(result):
        if result.returncode != 0:
            return [], (result.stderr or result.stdout).strip()
        return [line.strip() for line in result.stdout.splitlines() if line.strip()], None
    dep_lines, err1 = clean(deps)
    use_lines, err2 = clean(uses)
    log_text = log.stdout.strip() if log.returncode == 0 else (log.stderr or log.stdout).strip()
    return {
        "deps": dep_lines,
        "dependents": use_lines,
        "log": log_text,
        "error": err1 or err2,
    }


def autoremove_preview() -> dict:
    try:
        result = _run_text(["autoremove", "--dry-run"], timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"lines": [], "item_count": 0, "error": str(exc)}
    if result.returncode != 0:
        return {"lines": [], "item_count": 0, "error": (result.stderr or result.stdout).strip() or "autoremove preview failed"}
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return {"lines": lines[:100], "item_count": len(lines), "error": None}


def doctor_report() -> dict:
    try:
        result = _run_text(["doctor"], timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"output": "", "returncode": -1, "error": str(exc)}
    return {"output": (result.stdout + result.stderr).strip(), "returncode": result.returncode, "error": None}


def config_report() -> dict:
    try:
        result = _run_text(["config"], timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"output": "", "error": str(exc)}
    if result.returncode != 0:
        return {"output": (result.stderr or result.stdout).strip(), "error": "brew config failed"}
    return {"output": result.stdout.strip(), "error": None}


def services_list() -> dict:
    try:
        result = _run_text(["services", "list", "--json"], timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"services": [], "error": str(exc)}
    if result.returncode != 0:
        return {"services": [], "error": (result.stderr or result.stdout).strip() or "brew services failed"}
    try:
        data = json.loads(result.stdout or "[]")
    except ValueError as exc:
        return {"services": [], "error": f"invalid services JSON: {exc}"}
    if isinstance(data, dict):
        data = data.get("services") or []
    if not isinstance(data, list):
        return {"services": [], "error": "unexpected services JSON"}
    services = []
    for item in data:
        if isinstance(item, dict):
            services.append({
                "name": str(item.get("name") or ""),
                "status": str(item.get("status") or ""),
                "user": str(item.get("user") or ""),
                "file": str(item.get("file") or ""),
            })
    return {"services": services, "error": None}



def start_update() -> dict:
    return _start_process_task([BREW, "update"])


def start_pin(name: str, kind: str, pinned: bool) -> dict | None:
    if not _valid_name(name) or kind not in ("formula", "cask") or not isinstance(pinned, bool):
        return None
    flag = "--formula" if kind == "formula" else "--cask"
    verb = "pin" if pinned else "unpin"
    return _start_process_task([BREW, verb, flag, "--", name])


def start_autoremove() -> dict:
    return _start_process_task([BREW, "autoremove"])


def start_service(name: str, action: str) -> dict | None:
    if not _valid_name(name) or action not in ("start", "stop", "restart"):
        return None
    return _start_process_task([BREW, "services", action, "--", name])


def start_reinstall(name: str, kind: str) -> dict | None:
    if not _valid_name(name) or kind not in ("formula", "cask"):
        return None
    flag = "--formula" if kind == "formula" else "--cask"
    return _start_process_task([BREW, "reinstall", flag, "--", name])


def make_handler(
    package_fn: Callable[[], dict] = build_packages,
    upgrade_fn: Callable[[list[str], str], dict] = upgrade_packages,
    search_fn: Callable[[str], dict] = search_packages,
    install_fn: Callable[[str, str], dict | None] = start_install,
    task_fn: Callable[[str, int], dict | None] = get_task,
    upgrade_task_fn: Callable[[list[str], str], dict | None] = start_upgrade,
    uninstall_fn: Callable[[str, str, bool], dict | None] = start_uninstall,
    cleanup_preview_fn: Callable[[], dict] = cleanup_preview,
    cleanup_fn: Callable[[], dict] = start_cleanup,
    detail_fn: Callable[[str, str], dict] = package_detail,
    autoremove_preview_fn: Callable[[], dict] = autoremove_preview,
    doctor_fn: Callable[[], dict] = doctor_report,
    config_fn: Callable[[], dict] = config_report,
    services_fn: Callable[[], dict] = services_list,
    update_fn: Callable[[], dict] = start_update,
    pin_fn: Callable[[str, str, bool], dict | None] = start_pin,
    autoremove_fn: Callable[[], dict] = start_autoremove,
    service_fn: Callable[[str, str], dict | None] = start_service,
    reinstall_fn: Callable[[str, str], dict | None] = start_reinstall,
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status: int, body: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: dict):
            self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            expected_host = self.headers.get("Host", "")
            return origin is None or origin == f"http://{expected_host}"

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/token":
                self._json(200, {"token": CSRF_TOKEN})
                return
            if path == "/api/search":
                query = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "").get("q", [""])[0]
                self._json(200, search_fn(query))
                return
            if path == "/api/cleanup/preview":
                self._json(200, cleanup_preview_fn())
                return
            if path == "/api/package-detail":
                query = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                name = query.get("name", [""])[0]
                kind = query.get("kind", [""])[0]
                if not _valid_name(name) or kind not in ("formula", "cask"):
                    self._json(400, {"error": "invalid request"})
                else:
                    self._json(200, detail_fn(name, kind))
                return
            if path == "/api/autoremove/preview":
                self._json(200, autoremove_preview_fn())
                return
            if path == "/api/doctor":
                self._json(200, doctor_fn())
                return
            if path == "/api/config":
                self._json(200, config_fn())
                return
            if path == "/api/services":
                self._json(200, services_fn())
                return
            if path.startswith("/api/task/"):
                task_id = path[len("/api/task/"):]
                payload = task_fn(task_id, int(self.headers.get("X-Since", "0")))
                if payload is None:
                    self._json(404, {"error": "not found"})
                else:
                    self._json(200, payload)
                return
            if path == "/api/packages":
                try:
                    self._json(200, package_fn())
                except Exception as exc:
                    self._json(200, {"packages": [], "error": str(exc), "generated_at": "", "brew_version": ""})
                return
            try:
                body = INDEX_PATH.read_bytes().replace(b"__CSRF_TOKEN__", CSRF_TOKEN.encode())
                self._send(200, body, "text/html; charset=utf-8")
            except OSError:
                self._send(404, b"not found", "text/plain; charset=utf-8")

        def do_POST(self):
            route = self.path.split("?", 1)[0]
            if route not in ("/api/upgrade", "/api/install", "/api/uninstall", "/api/cleanup", "/api/update", "/api/pin", "/api/autoremove", "/api/service", "/api/reinstall"):
                self._json(404, {"ok": False, "output": "not found", "returncode": -1})
                return
            if not self._origin_ok():
                self._json(403, {"ok": False, "output": "forbidden origin", "returncode": -1})
                return
            if self.headers.get("X-Brew-Desk-Token") != CSRF_TOKEN:
                self._json(403, {"ok": False, "output": "forbidden", "returncode": -1})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0 or length > 65536:
                    raise ValueError("invalid length")
                data = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError("invalid body")
                if route == "/api/install":
                    name = data.get("name")
                    kind = data.get("kind")
                    if not isinstance(name, str) or kind not in ("formula", "cask"):
                        raise ValueError("invalid body")
                    task = install_fn(name, kind)
                    if task is None:
                        self._json(400, {"error": "invalid request"})
                    else:
                        self._json(200, task)
                elif route == "/api/uninstall":
                    name = data.get("name")
                    kind = data.get("kind")
                    zap = data.get("zap", False)
                    if not isinstance(name, str) or kind not in ("formula", "cask") or not isinstance(zap, bool):
                        raise ValueError("invalid body")
                    task = uninstall_fn(name, kind, zap)
                    if task is None:
                        self._json(400, {"error": "invalid request"})
                    else:
                        self._json(200, task)
                elif route == "/api/cleanup":
                    self._json(200, cleanup_fn())
                elif route == "/api/update":
                    self._json(200, update_fn())
                elif route == "/api/pin":
                    name, kind, pinned = data.get("name"), data.get("kind"), data.get("pinned")
                    if not isinstance(name, str) or kind not in ("formula", "cask") or not isinstance(pinned, bool):
                        raise ValueError("invalid body")
                    task = pin_fn(name, kind, pinned)
                    self._json(200, task) if task else self._json(400, {"error": "invalid request"})
                elif route == "/api/autoremove":
                    self._json(200, autoremove_fn())
                elif route == "/api/service":
                    name, action = data.get("name"), data.get("action")
                    if not isinstance(name, str) or action not in ("start", "stop", "restart"):
                        raise ValueError("invalid body")
                    task = service_fn(name, action)
                    self._json(200, task) if task else self._json(400, {"error": "invalid request"})
                elif route == "/api/reinstall":
                    name, kind = data.get("name"), data.get("kind")
                    if not isinstance(name, str) or kind not in ("formula", "cask"):
                        raise ValueError("invalid body")
                    task = reinstall_fn(name, kind)
                    self._json(200, task) if task else self._json(400, {"error": "invalid request"})
                else:
                    names = data.get("names")
                    kind = data.get("kind")
                    if not isinstance(names, list) or kind not in ("formula", "cask"):
                        raise ValueError("invalid body")
                    task = upgrade_task_fn(names, kind)
                    if task is None:
                        self._json(400, {"error": "invalid request"})
                    else:
                        self._json(200, task)
            except (ValueError, json.JSONDecodeError):
                self._json(400, {"ok": False, "output": "invalid JSON body", "returncode": -1})

    return Handler


def start_server(
    host: str = "127.0.0.1",
    port: int = 0,
    package_fn: Callable[[], dict] = build_packages,
    upgrade_fn: Callable[[list[str], str], dict] = upgrade_packages,
) -> tuple[ThreadingHTTPServer, str]:
    httpd = ThreadingHTTPServer((host, port), make_handler(package_fn, upgrade_fn))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, f"http://{host}:{httpd.server_port}"

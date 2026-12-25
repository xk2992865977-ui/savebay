#!/usr/bin/env python3
"""SaveBay Local Action Workbench server (zero third-party dependencies).

Replaces the old read-only static HTML status viewer with an on-demand,
security-hardened local HTTP console (`127.0.0.1:<random-port>`) that actually
executes real actions:
  1. 0-token local plasmid inspection + vector SVG map & sequencing template check
  2. Real-time full-history pitfall search (`search.py`) + commit timeline + file preview
  3. 1-click atomic new project / parallel track scaffolding & safe tool ZIP import
  4. Recent output quick-open (`paper-notes/`, `00_inbox/`, workspaces)
  5. AI client connection diagnostics, 1-click link/repair, health check, demo & upgrade

Security & lifecycle guarantees:
  - Binds strictly to `127.0.0.1:0` (never exposed on LAN).
  - Enforces Host, Origin, Sec-Fetch-Site checks against DNS Rebinding & CSRF.
  - One-time `boot_nonce` -> `HttpOnly; SameSite=Strict` cookie + 302 redirect to `/`.
  - Every state-changing POST verifies `X-SaveBay-Token` CSRF header.
  - Single-instance lock stored in `~/.config/agent-hub/runtime/<hash>.json` (0600,
    never inside the SaveBay repository).
  - Multi-tab heartbeat + `pagehide` beacon + idle watchdog guarantees 0 zombie processes.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import http.cookies
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import check as hub_check
import demo as hub_demo
import discover
import scaffold
import search as hub_search

MAX_JSON_BODY = 1 * 1024 * 1024
MAX_UPLOAD_BODY = 28 * 1024 * 1024  # base64 overhead for <=20MB payload
BOOT_NONCE_TTL = 60.0
DEFAULT_CLOSE_GRACE = 20.0
DEFAULT_IDLE_TIMEOUT = 35.0
UPLOAD_ENDPOINTS = {
    "/api/tools/plasmid/inspect",
    "/api/tools/sequencing/inspect",
    "/api/tools/import-zip",
}


def _runtime_dir() -> Path:
    d = scaffold._user_home() / ".config" / "agent-hub" / "runtime"
    d.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            d.chmod(0o700)
        except OSError:
            pass
    return d


def _root_hash(root_real: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(root_real)).encode("utf-8")).hexdigest()[:16]


def _runtime_file(root_real: Path) -> Path:
    return _runtime_dir() / f"console-{_root_hash(root_real)}.json"


def _write_runtime_info(path: Path, data: dict[str, object]) -> None:
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(raw)
    if os.name != "nt":
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
    os.replace(tmp, path)


def _read_runtime_info(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _read_release_version(root_real: Path) -> str:
    for rel in ("hub-release.json", ".claude-plugin/plugin.json"):
        p = root_real / rel
        if p.is_file():
            try:
                v = str(json.loads(p.read_text(encoding="utf-8")).get("version") or "").strip()
                if v:
                    return v
            except (OSError, json.JSONDecodeError):
                pass
    return "dev"


def _is_path_allowed_for_read_or_open(root_real: Path, raw_path: str, allow_dirs: bool = True) -> Path:
    if not raw_path or "\x00" in raw_path:
        raise ValueError("路径为空或非法")
    target = Path(raw_path).expanduser().resolve()
    if not target.exists():
        raise ValueError("目标路径不存在")
    allowed_bases = [root_real] + [Path(a["path"]).resolve() for a in scaffold.get_allowed_areas(root_real)]
    if not any(discover.is_within(target, base) for base in allowed_bases):
        raise PermissionError("目标路径超出 SaveBay 允许访问的安全边界")
    if target.is_dir():
        if not allow_dirs:
            raise ValueError("目标是目录而非文件")
        return target
    ext = target.suffix.lower()
    if ext not in scaffold.SAFE_OPEN_EXTS:
        raise PermissionError(f"安全策略禁止打开 `{ext or '无后缀'}` 类型文件")
    return target


def _open_os_path(target: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _launch_os_terminal(kind: str, target_dir: Path) -> str:
    if kind not in {"shell", "claude", "codex"}:
        raise ValueError("不支持的终端启动类型")
    if not target_dir.is_dir():
        raise ValueError("目标目录不存在")
    if kind in {"claude", "codex"} and not shutil.which(kind):
        raise ValueError(f"本机未检测到 `{kind}` 命令行程序，请先确认已安装并在 PATH 中")

    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        if kind == "shell":
            subprocess.Popen(
                ["powershell.exe", "-NoLogo", "-NoExit", "-Command", "Set-Location -LiteralPath $env:SB_TARGET_DIR"],
                cwd=str(target_dir),
                env={**os.environ, "SB_TARGET_DIR": str(target_dir)},
                creationflags=flags,
            )
            return "已在目标目录打开 PowerShell 终端"
        cli_bin = shutil.which(kind) or kind
        subprocess.Popen(
            ["powershell.exe", "-NoLogo", "-NoExit", "-Command", "Set-Location -LiteralPath $env:SB_TARGET_DIR; & $env:SB_CLI_BIN"],
            cwd=str(target_dir),
            env={**os.environ, "SB_TARGET_DIR": str(target_dir), "SB_CLI_BIN": cli_bin},
            creationflags=flags,
        )
        return f"已在目标目录拉起 {kind}"
    if sys.platform == "darwin":
        if kind == "shell":
            subprocess.Popen(["open", "-a", "Terminal", str(target_dir)])
            return "已在目标目录打开 macOS 终端"
        script_cmd = f"cd {json.dumps(str(target_dir))} && {kind}"
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script {json.dumps(script_cmd)}'])
        return f"已在 macOS 终端拉起 {kind}"
    # Linux best-effort
    for term, args in (
        ("x-terminal-emulator", ["-e", kind] if kind != "shell" else []),
        ("gnome-terminal", ["--working-directory", str(target_dir), *(("--", kind) if kind != "shell" else ())]),
    ):
        exe = shutil.which(term)
        if exe:
            subprocess.Popen([exe, *args], cwd=str(target_dir))
            return f"已启动终端 ({kind})"
    raise ValueError("当前 Linux 环境未找到受支持的图形终端模拟器")


class ConsoleState:
    def __init__(
        self,
        root_real: Path,
        idle_timeout: float = DEFAULT_IDLE_TIMEOUT,
        close_grace: float = DEFAULT_CLOSE_GRACE,
        auto_shutdown: bool = True,
    ) -> None:
        self.root_real = root_real
        self.root_hash = _root_hash(root_real)
        self.version = _read_release_version(root_real)
        self.session_id = secrets.token_urlsafe(32)
        self.csrf_token = secrets.token_urlsafe(32)
        self.reopen_key = secrets.token_urlsafe(32)
        self.boot_nonces: dict[str, float] = {}
        self.active_tabs: dict[str, float] = {}
        self.had_client = False
        self.last_activity = time.monotonic()
        self.all_tabs_closed_at: float | None = None
        self.idle_timeout = max(0.1, float(idle_timeout))
        self.close_grace = max(0.05, float(close_grace))
        self.auto_shutdown = auto_shutdown
        self.active_long_tasks = 0
        self.lock = threading.Lock()
        self.task_lock = threading.Lock()
        self.shutdown_event = threading.Event()
        self.ui_html_path = SCRIPT_DIR / "console_ui.html"

    def issue_boot_nonce(self) -> str:
        now = time.monotonic()
        nonce = secrets.token_urlsafe(32)
        with self.lock:
            self.boot_nonces = {k: exp for k, exp in self.boot_nonces.items() if exp > now}
            self.boot_nonces[nonce] = now + BOOT_NONCE_TTL
            self.last_activity = now
            self.all_tabs_closed_at = None
        return nonce

    def consume_boot_nonce(self, nonce: str) -> bool:
        if not nonce:
            return False
        now = time.monotonic()
        with self.lock:
            self.boot_nonces = {k: exp for k, exp in self.boot_nonces.items() if exp > now}
            for stored in list(self.boot_nonces):
                if hmac.compare_digest(stored, nonce):
                    del self.boot_nonces[stored]
                    self.last_activity = now
                    self.had_client = True
                    self.all_tabs_closed_at = None
                    return True
        return False

    def record_heartbeat(self, tab_id: str) -> None:
        now = time.monotonic()
        with self.lock:
            self.had_client = True
            self.last_activity = now
            self.all_tabs_closed_at = None
            if tab_id:
                self.active_tabs[tab_id[:64]] = now
            stale_before = now - max(15.0, self.idle_timeout)
            self.active_tabs = {k: ts for k, ts in self.active_tabs.items() if ts >= stale_before}

    def record_tab_close(self, tab_id: str) -> None:
        now = time.monotonic()
        with self.lock:
            if tab_id:
                self.active_tabs.pop(tab_id[:64], None)
            if not self.active_tabs and self.had_client:
                self.all_tabs_closed_at = now

    def should_exit(self) -> bool:
        if self.shutdown_event.is_set():
            return True
        if not self.auto_shutdown:
            return False
        now = time.monotonic()
        with self.lock:
            if self.active_long_tasks > 0:
                return False
            if self.all_tabs_closed_at is not None and (now - self.all_tabs_closed_at) >= self.close_grace:
                return True
            if (now - self.last_activity) >= self.idle_timeout:
                return True
        return False

    def render_html(self) -> bytes:
        raw = self.ui_html_path.read_text(encoding="utf-8")
        return raw.replace("__SAVEBAY_CSRF__", self.csrf_token).encode("utf-8")


class SaveBayHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler_cls: type[BaseHTTPRequestHandler], state: ConsoleState):
        self.state = state
        super().__init__(server_address, handler_cls)


class ConsoleHandler(BaseHTTPRequestHandler):
    server: SaveBayHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: object) -> None:
        return  # Keep local launcher console output clean

    @property
    def st(self) -> ConsoleState:
        return self.server.state

    def _expected_host(self) -> str:
        return f"127.0.0.1:{self.server.server_port}"

    def _check_host_and_origin(self, require_same_origin: bool = False) -> bool:
        host = (self.headers.get("Host") or "").strip()
        if host != self._expected_host():
            self._send_json(403, {"ok": False, "error": "禁止非法 Host 访问"})
            return False
        origin = (self.headers.get("Origin") or "").strip()
        expected_origin = f"http://{self._expected_host()}"
        if origin and origin != expected_origin:
            self._send_json(403, {"ok": False, "error": "禁止跨站 Origin 访问"})
            return False
        sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if require_same_origin and sfs and sfs not in {"same-origin", "none"}:
            self._send_json(403, {"ok": False, "error": "禁止跨站请求"})
            return False
        return True

    def _has_valid_cookie(self) -> bool:
        raw_cookie = self.headers.get("Cookie") or ""
        if not raw_cookie:
            return False
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(raw_cookie)
        except http.cookies.CookieError:
            return False
        morsel = jar.get("sb_sid")
        if morsel is None:
            return False
        return hmac.compare_digest(morsel.value, self.st.session_id)

    def _check_auth(self, require_csrf: bool = False) -> bool:
        if not self._check_host_and_origin(require_same_origin=True):
            return False
        if not self._has_valid_cookie():
            self._send_json(401, {"ok": False, "error": "会话未认证，请重新从 SaveBay 入口打开"})
            return False
        if require_csrf:
            tok = (self.headers.get("X-SaveBay-Token") or "").strip()
            if not tok or not hmac.compare_digest(tok, self.st.csrf_token):
                self._send_json(403, {"ok": False, "error": "缺少或无效的安全令牌"})
                return False
        with self.st.lock:
            self.st.last_activity = time.monotonic()
        return True

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, code: int, obj: dict[str, object]) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self, max_bytes: int = MAX_JSON_BODY) -> dict[str, object]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError as exc:
            raise ValueError("无效的 Content-Length") from exc
        if length < 0 or length > max_bytes:
            raise OverflowError("请求体积超过安全上限")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求 JSON 格式错误") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体必须为 JSON 对象")
        return data

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/health":
            if not self._check_host_and_origin():
                return
            self._send_json(200, {"ok": True, "root_hash": self.st.root_hash, "pid": os.getpid(), "version": self.st.version})
            return

        if path == "/":
            if not self._check_host_and_origin():
                return
            boot_vals = qs.get("boot")
            if boot_vals:
                if not self.st.consume_boot_nonce(boot_vals[0]):
                    self._send_json(403, {"ok": False, "error": "启动票据无效或已过期，请重新双击 SaveBay 打开"})
                    return
                self.send_response(302)
                self._send_security_headers()
                self.send_header("Set-Cookie", f"sb_sid={self.st.session_id}; HttpOnly; SameSite=Strict; Path=/")
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if not self._has_valid_cookie():
                self._send_json(401, {"ok": False, "error": "请从 SaveBay 启动器打开控制台"})
                return
            body = self.st.render_html()
            self.send_response(200)
            self._send_security_headers()
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'",
            )
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if not self._check_auth(require_csrf=False):
            return

        try:
            if path == "/api/overview":
                root = self.st.root_real
                tool_scan = discover.discover_tools(root, 4096)
                projects_brief = scaffold.summarize_projects(root)
                self._send_json(200, {
                    "ok": True,
                    "version": self.st.version,
                    "root": root.as_posix(),
                    "parent_dir": root.parent.as_posix(),
                    "demo_installed": (root / hub_demo.DEMO_DIR_NAME).is_dir(),
                    "projects": projects_brief,
                    "tools": tool_scan.get("tools", []),
                    "packs": tool_scan.get("packs", []),
                    "shared_files": scaffold.list_shared_files(root),
                    "recent_outputs": scaffold.list_recent_outputs(root, limit=25),
                    "timeline": scaffold.list_history_timeline(root, limit=25),
                    "areas": scaffold.get_allowed_areas(root),
                    "clients": scaffold.detect_clients(root),
                    "cli_available": {
                        "claude": bool(shutil.which("claude")),
                        "codex": bool(shutil.which("codex")),
                    },
                })
                return

            if path == "/api/search":
                q = (qs.get("q", [""])[0] or "").strip()
                scope = (qs.get("scope", ["all"])[0] or "all").strip()
                project = (qs.get("project", [""])[0] or "").strip() or None
                use_regex = (qs.get("regex", ["0"])[0] or "0") in {"1", "true", "yes"}
                if not q:
                    self._send_json(200, {"ok": True, "query": "", "total_hits": 0, "hits": []})
                    return
                res = hub_search.search_hub(self.st.root_real, q, project=project, scope=scope, use_regex=use_regex, limit=30)
                self._send_json(200, {"ok": True, **res})
                return

            if path == "/api/preview":
                raw_path = (qs.get("path", [""])[0] or "").strip()
                line_no = max(1, int(qs.get("line", ["1"])[0] or "1"))
                target = _is_path_allowed_for_read_or_open(self.st.root_real, raw_path, allow_dirs=False)
                if target.stat().st_size > 2 * 1024 * 1024:
                    raise ValueError("预览文件超过 2 MB，请直接用本机软件打开")
                lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
                start = max(1, line_no - 20)
                end = min(len(lines), line_no + 25)
                snippet = [{"line": idx, "text": lines[idx - 1]} for idx in range(start, end + 1)]
                self._send_json(200, {
                    "ok": True,
                    "path": target.as_posix(),
                    "name": target.name,
                    "focus_line": line_no,
                    "total_lines": len(lines),
                    "lines": snippet,
                })
                return

            if path == "/api/browse":
                area = (qs.get("area", ["inbox"])[0] or "inbox").strip()
                rel = (qs.get("rel", [""])[0] or "").strip()
                exts_raw = (qs.get("exts", [""])[0] or "").strip()
                exts = [e.strip() for e in exts_raw.split(",") if e.strip()] if exts_raw else None
                res = scaffold.browse_safe_files(self.st.root_real, area_id=area, rel_path=rel, exts=exts)
                self._send_json(200, res)
                return

            self._send_json(404, {"ok": False, "error": "未知接口"})
        except PermissionError as exc:
            self._send_json(403, {"ok": False, "error": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": str(exc)})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path == "/api/reopen":
            if not self._check_host_and_origin():
                return
            key = (self.headers.get("X-SaveBay-Reopen") or "").strip()
            if not key or not hmac.compare_digest(key, self.st.reopen_key):
                self._send_json(403, {"ok": False, "error": "无效的唤醒密钥"})
                return
            nonce = self.st.issue_boot_nonce()
            self._send_json(200, {"ok": True, "boot": nonce})
            return

        if path == "/api/tab-close":
            # Called via navigator.sendBeacon (carries HttpOnly cookie + Origin, no custom header)
            if not self._check_auth(require_csrf=False):
                return
            try:
                body = self._read_json_body(max_bytes=4096)
            except Exception:
                body = {}
            self.st.record_tab_close(str(body.get("tab_id") or ""))
            self._send_json(200, {"ok": True})
            return

        if not self._check_auth(require_csrf=True):
            return

        try:
            max_len = MAX_UPLOAD_BODY if path in UPLOAD_ENDPOINTS else MAX_JSON_BODY
            body = self._read_json_body(max_bytes=max_len)
            root = self.st.root_real

            if path == "/api/heartbeat":
                self.st.record_heartbeat(str(body.get("tab_id") or ""))
                self._send_json(200, {"ok": True})
                return

            if path == "/api/shutdown":
                self.st.shutdown_event.set()
                self._send_json(200, {"ok": True, "message": "SaveBay 控制台正在安全关闭"})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            if path == "/api/new-project":
                res = scaffold.new_project(
                    root=root,
                    title=str(body.get("title") or ""),
                    goal=str(body.get("goal") or ""),
                    project_id=str(body.get("project_id") or "") or None,
                    workspace=str(body.get("workspace") or "") or None,
                    skip_workspace=bool(body.get("skip_workspace", False)),
                    shared_files=list(body.get("shared_files") or []),
                    tools=list(body.get("tools") or []),
                    aliases=list(body.get("aliases") or []),
                )
                self._send_json(200, res)
                return

            if path == "/api/new-track":
                res = scaffold.new_track(
                    root=root,
                    project_id=str(body.get("project_id") or ""),
                    title=str(body.get("title") or ""),
                    goal=str(body.get("goal") or ""),
                    track_id=str(body.get("track_id") or "") or None,
                    aliases=list(body.get("aliases") or []),
                )
                self._send_json(200, res)
                return

            if path == "/api/demo":
                act = str(body.get("action") or "").strip().lower()
                if act == "install":
                    res = hub_demo.install_demo(root)
                elif act == "clean":
                    res = hub_demo.clean_demo(root)
                else:
                    raise ValueError("action 必须为 install 或 clean")
                self._send_json(200, {"ok": True, **res})
                return

            if path == "/api/check":
                res = hub_check.run_check(root, check_scripts=True)
                self._send_json(200, {"ok": True, "report": res})
                return

            if path == "/api/open-path":
                target = _is_path_allowed_for_read_or_open(root, str(body.get("path") or ""), allow_dirs=True)
                _open_os_path(target)
                self._send_json(200, {"ok": True, "opened": target.as_posix()})
                return

            if path == "/api/launch-terminal":
                kind = str(body.get("kind") or "shell").strip().lower()
                raw_dir = str(body.get("dir") or "").strip() or root.as_posix()
                target = _is_path_allowed_for_read_or_open(root, raw_dir, allow_dirs=True)
                if not target.is_dir():
                    target = target.parent
                msg = _launch_os_terminal(kind, target)
                self._send_json(200, {"ok": True, "message": msg})
                return

            if path == "/api/tools/plasmid/inspect":
                if body.get("demo"):
                    demo_gb = root / "_template" / "demo-project" / "references" / "pDemoVec.gb"
                    if not demo_gb.is_file():
                        raise ValueError("未找到内置演示质粒 pDemoVec.gb")
                    res = scaffold.inspect_plasmid_bytes(root, demo_gb.name, demo_gb.read_bytes())
                elif body.get("safe_path"):
                    target = _is_path_allowed_for_read_or_open(root, str(body["safe_path"]), allow_dirs=False)
                    res = scaffold.inspect_plasmid_bytes(root, target.name, target.read_bytes())
                else:
                    raw_b64 = str(body.get("content_b64") or "")
                    if not raw_b64:
                        raise ValueError("请拖入或选择一个质粒序列文件")
                    data = base64.b64decode(raw_b64, validate=True)
                    res = scaffold.inspect_plasmid_bytes(root, str(body.get("filename") or "plasmid.gb"), data)
                self._send_json(200, res)
                return

            if path == "/api/tools/sequencing/inspect":
                if body.get("safe_path"):
                    target = _is_path_allowed_for_read_or_open(root, str(body["safe_path"]), allow_dirs=False)
                    res = scaffold.inspect_sequencing_bytes(root, target.name, target.read_bytes())
                else:
                    raw_b64 = str(body.get("content_b64") or "")
                    if not raw_b64:
                        raise ValueError("请拖入或选择一个序列或测序模板文件")
                    data = base64.b64decode(raw_b64, validate=True)
                    res = scaffold.inspect_sequencing_bytes(root, str(body.get("filename") or "sample.gb"), data)
                self._send_json(200, res)
                return

            if path == "/api/tools/import-zip":
                raw_b64 = str(body.get("content_b64") or "")
                if not raw_b64:
                    raise ValueError("请选择工具包 .zip 文件")
                data = base64.b64decode(raw_b64, validate=True)
                res = scaffold.import_tool_zip(root, data, force_id=str(body.get("force_id") or "") or None)
                self._send_json(200, res)
                return

            if path in {"/api/link-clients", "/api/update-hub"}:
                if not self.st.task_lock.acquire(blocking=False):
                    self._send_json(409, {"ok": False, "error": "已有后台维护任务正在执行，请稍候片刻"})
                    return
                with self.st.lock:
                    self.st.active_long_tasks += 1
                try:
                    if path == "/api/link-clients":
                        out = _run_link_clients(root)
                        self._send_json(200, {**out, "clients": scaffold.detect_clients(root)})
                    else:
                        out = _run_update_hub(
                            root,
                            dry_run=bool(body.get("dry_run", True)),
                            rollback=bool(body.get("rollback", False)),
                        )
                        self._send_json(200, out)
                finally:
                    with self.st.lock:
                        self.st.active_long_tasks = max(0, self.st.active_long_tasks - 1)
                        self.st.last_activity = time.monotonic()
                    self.st.task_lock.release()
                return

            self._send_json(404, {"ok": False, "error": "未知操作接口"})
        except OverflowError as exc:
            self._send_json(413, {"ok": False, "error": str(exc)})
        except PermissionError as exc:
            self._send_json(403, {"ok": False, "error": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": str(exc)})


def _run_link_clients(root: Path) -> dict[str, object]:
    if sys.platform == "win32":
        script = root / "link_skills.ps1"
        if not script.is_file():
            raise ValueError("未找到 link_skills.ps1")
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    else:
        script = root / "link_skills.sh"
        if not script.is_file():
            raise ValueError("未找到 link_skills.sh")
        cmd = ["bash", str(script)]
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output": output}


def _run_update_hub(root: Path, dry_run: bool = True, rollback: bool = False) -> dict[str, object]:
    if sys.platform == "win32":
        script = root / "update_hub.ps1"
        if not script.is_file():
            raise ValueError("未找到 update_hub.ps1")
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        if dry_run:
            cmd.append("-DryRun")
        if rollback:
            cmd.append("-Rollback")
    else:
        script = root / "update_hub.sh"
        if not script.is_file():
            raise ValueError("未找到 update_hub.sh")
        cmd = ["bash", str(script)]
        if dry_run:
            cmd.append("--dry-run")
        if rollback:
            cmd.append("--rollback")
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output": output, "dry_run": dry_run, "rollback": rollback}


def start_server(
    root: Path,
    idle_timeout: float = DEFAULT_IDLE_TIMEOUT,
    close_grace: float = DEFAULT_CLOSE_GRACE,
    auto_shutdown: bool = True,
    write_runtime: bool = True,
) -> tuple[SaveBayHTTPServer, threading.Thread, Path | None]:
    root_real = root.resolve()
    state = ConsoleState(root_real, idle_timeout=idle_timeout, close_grace=close_grace, auto_shutdown=auto_shutdown)
    httpd = SaveBayHTTPServer(("127.0.0.1", 0), ConsoleHandler, state)
    rt_path: Path | None = None
    if write_runtime:
        rt_path = _runtime_file(root_real)
        _write_runtime_info(rt_path, {
            "pid": os.getpid(),
            "port": httpd.server_port,
            "root": root_real.as_posix(),
            "root_hash": state.root_hash,
            "reopen_key": state.reopen_key,
        })

    def _watchdog() -> None:
        while not state.shutdown_event.is_set():
            if state.should_exit():
                state.shutdown_event.set()
                try:
                    httpd.shutdown()
                except Exception:
                    pass
                break
            time.sleep(0.2 if idle_timeout < 5.0 else 1.0)

    wd = threading.Thread(target=_watchdog, daemon=True)
    wd.start()
    return httpd, wd, rt_path


def _try_reopen_existing(root_real: Path) -> str | None:
    rt_path = _runtime_file(root_real)
    info = _read_runtime_info(rt_path)
    if not info:
        return None
    port = info.get("port")
    key = str(info.get("reopen_key") or "")
    if not isinstance(port, int) or not key:
        return None
    url = f"http://127.0.0.1:{port}/api/reopen"
    req = urllib.request.Request(url, data=b"{}", method="POST", headers={"X-SaveBay-Reopen": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("ok") and data.get("boot"):
                return f"http://127.0.0.1:{port}/?boot={urllib.parse.quote(str(data['boot']))}"
    except Exception:
        try:
            rt_path.unlink()
        except OSError:
            pass
    return None


def _spawn_background_server(root_real: Path) -> str:
    py = Path(sys.executable)
    if sys.platform == "win32":
        pyw = py.with_name("pythonw.exe")
        exe = str(pyw if pyw.is_file() else py)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(
            [exe, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--serve", "--root", str(root_real)],
            cwd=str(root_real),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
    else:
        subprocess.Popen(
            [str(py), "-B", "-X", "utf8", str(Path(__file__).resolve()), "--serve", "--root", str(root_real)],
            cwd=str(root_real),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        url = _try_reopen_existing(root_real)
        if url:
            return url
        time.sleep(0.15)
    raise RuntimeError("本地控制台启动超时，请检查本机防火墙或 Python 环境")


def launch_console(root: Path, open_browser: bool = True) -> str:
    root_real = root.resolve()
    url = _try_reopen_existing(root_real)
    if not url:
        url = _spawn_background_server(root_real)
    if open_browser:
        webbrowser.open(url)
    return url


def main(argv: list[str] | None = None) -> int:
    discover.configure_stdio()
    parser = argparse.ArgumentParser(description="SaveBay 本地交互动作工作台")
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--launch", action="store_true", help="后台拉起（或复用）控制台并打开浏览器")
    parser.add_argument("--serve", action="store_true", help="前台运行本地 HTTP 服务")
    parser.add_argument("--no-open", action="store_true", help="仅返回 URL 不自动弹浏览器")
    parser.add_argument("--idle-timeout", type=float, default=DEFAULT_IDLE_TIMEOUT)
    args = parser.parse_args(argv)

    root = discover.resolve_root(args.root if args.root else Path(__file__))
    if args.serve:
        httpd, _wd, rt_path = start_server(root, idle_timeout=args.idle_timeout, auto_shutdown=True, write_runtime=True)
        try:
            httpd.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
            if rt_path is not None:
                try:
                    info = _read_runtime_info(rt_path)
                    if info and info.get("pid") == os.getpid():
                        rt_path.unlink()
                except OSError:
                    pass
        return 0

    # Default or --launch
    url = launch_console(root, open_browser=not args.no_open)
    print(f"[SaveBay 工作台已就绪] {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

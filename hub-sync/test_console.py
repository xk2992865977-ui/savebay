#!/usr/bin/env python3
"""Security, scaffold, HTTP Action Workbench, lifecycle, and MCP App tests for SaveBay v1.5."""
from __future__ import annotations

import base64
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import check as hub_check
import console as hub_console
import mcp_app
import scaffold


def _make_mini_hub(base: Path) -> Path:
    hub = base / "agent-hub"
    (hub / "hub-sync").mkdir(parents=True)
    (hub / "hub-sync" / "SKILL.md").write_text("---\nname: hub-sync\n---\n# hub-sync\n", encoding="utf-8")
    (hub / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
    (hub / "_shared").mkdir()
    (hub / "_shared" / "README.md").write_text("# Shared\n", encoding="utf-8")
    (hub / "_shared" / "lab_rules.md").write_text("# 实验室规范\n抗体稀释比 1:2000\n", encoding="utf-8")
    for tier in ("core", "pro", "custom"):
        (hub / "_tools" / tier).mkdir(parents=True)
    (hub / "_template" / "tracks").mkdir(parents=True)
    real_root = SCRIPT_DIR.parent
    demo_src = real_root / "_template" / "demo-project"
    if demo_src.is_dir():
        shutil.copytree(demo_src, hub / "_template" / "demo-project")
    plasmid_src = real_root / "_tools" / "core" / "plasmid-cloning"
    if plasmid_src.is_dir():
        shutil.copytree(plasmid_src, hub / "_tools" / "core" / "plasmid-cloning")
        (hub / "_tools" / "core" / "sequencing-order").mkdir(parents=True, exist_ok=True)
        (hub / "_tools" / "core" / "sequencing-order" / "SKILL.md").write_text("---\nname: sequencing-order\n---\n# seq\n", encoding="utf-8")
    (base / "00_inbox").mkdir(exist_ok=True)
    (base / "paper-notes" / "skim").mkdir(parents=True, exist_ok=True)
    (base / "paper-notes" / "skim" / "2026-kinase.html").write_text("<html>ok</html>", encoding="utf-8")
    return hub


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class ScaffoldTests(unittest.TestCase):
    def test_new_project_and_track_and_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            hub = _make_mini_hub(base)

            res = scaffold.new_project(
                hub,
                title="激酶磷酸化筛选",
                goal="完成突变体构建与验证",
                project_id="kinase-screen",
                shared_files=["lab_rules.md"],
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["check_ok"], res["check_issues"])
            self.assertTrue((hub / "kinase-screen" / "SKILL.md").is_file())
            self.assertTrue((hub / "kinase-screen" / "PROGRESS.md").is_file())
            self.assertTrue((base / "kinase-screen").is_dir())
            self.assertIn("../_shared/lab_rules.md", (hub / "kinase-screen" / "SKILL.md").read_text(encoding="utf-8"))

            # Duplicate ID rejected
            with self.assertRaises(ValueError):
                scaffold.new_project(hub, title="dup", project_id="kinase-screen")
            # Windows reserved device name rejected
            with self.assertRaises(ValueError):
                scaffold.new_project(hub, title="bad", project_id="con")

            # Add parallel track & verify 0 index drift
            tr = scaffold.new_track(hub, "kinase-screen", title="蛋白纯化", goal="IPTG 条件摸索", track_id="purification")
            self.assertTrue(tr["ok"])
            self.assertTrue(tr["check_ok"], tr["check_issues"])
            full_chk = hub_check.run_check(hub, check_scripts=False)
            self.assertTrue(full_chk["ok"], full_chk["issues"])

            # Recent outputs discovery
            outs = scaffold.list_recent_outputs(hub)
            self.assertTrue(any(o["name"] == "2026-kinase.html" for o in outs))

    def test_import_tool_zip_security(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hub = _make_mini_hub(Path(td).resolve())
            good_zip = _make_zip({
                "my-tool/SKILL.md": b"---\nname: my-tool\ntitle: My Tool\ndescription: demo\n---\n# My Tool\n",
                "my-tool/helper.py": b"print('ok')\n",
            })
            res = scaffold.import_tool_zip(hub, good_zip)
            self.assertTrue(res["ok"])
            self.assertEqual(res["tool_id"], "my-tool")
            self.assertTrue((hub / "_tools" / "custom" / "my-tool" / "SKILL.md").is_file())

            # Duplicate ID blocked
            with self.assertRaises(ValueError):
                scaffold.import_tool_zip(hub, good_zip)

            # Zip Slip blocked
            evil_zip = _make_zip({"../escape/SKILL.md": b"---\nname: bad\n---\n"})
            with self.assertRaises(ValueError):
                scaffold.import_tool_zip(hub, evil_zip)

            # Missing SKILL.md blocked
            no_skill = _make_zip({"foo/readme.txt": b"hi"})
            with self.assertRaises(ValueError):
                scaffold.import_tool_zip(hub, no_skill)

            # Symlink inside ZIP blocked
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zi = zipfile.ZipInfo("sym/SKILL.md")
                zi.external_attr = (0o120777 << 16)
                zf.writestr(zi, b"/etc/passwd")
            with self.assertRaises(ValueError):
                scaffold.import_tool_zip(hub, buf.getvalue())


class ConsoleSecurityAndApiTests(unittest.TestCase):
    def _req(self, port: int, method: str, path: str, headers: dict[str, str] | None = None, body: bytes = b"") -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            hdrs = {"Host": f"127.0.0.1:{port}"}
            if headers:
                hdrs.update(headers)
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, data
        finally:
            conn.close()

    def test_security_auth_actions_and_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hub = _make_mini_hub(Path(td).resolve())
            httpd, _wd, _rt = hub_console.start_server(hub, idle_timeout=60.0, close_grace=10.0, auto_shutdown=False, write_runtime=False)
            t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            t.start()
            port = httpd.server_port
            try:
                # 1. DNS Rebinding Host check -> 403
                code, _, _ = self._req(port, "GET", "/api/health", headers={"Host": f"evil.com:{port}"})
                self.assertEqual(code, 403)

                # 2. Unauthenticated API call -> 401
                code, _, _ = self._req(port, "GET", "/api/overview")
                self.assertEqual(code, 401)

                # 3. Issue & consume one-time boot nonce -> 302 + HttpOnly cookie, replay -> 403
                nonce = httpd.state.issue_boot_nonce()
                code, hdrs, _ = self._req(port, "GET", f"/?boot={nonce}")
                self.assertEqual(code, 302)
                self.assertEqual(hdrs.get("location"), "/")
                set_cookie = hdrs.get("set-cookie", "")
                self.assertIn("HttpOnly", set_cookie)
                self.assertIn("SameSite=Strict", set_cookie)
                cookie_pair = set_cookie.split(";", 1)[0]

                code_replay, _, _ = self._req(port, "GET", f"/?boot={nonce}")
                self.assertEqual(code_replay, 403)

                # 4. Authenticated GET / returns HTML with CSRF meta
                code, hdrs, html_bytes = self._req(port, "GET", "/", headers={"Cookie": cookie_pair})
                self.assertEqual(code, 200)
                self.assertIn("frame-ancestors 'none'", hdrs.get("content-security-policy", ""))
                self.assertIn(httpd.state.csrf_token.encode("utf-8"), html_bytes)

                # 5. POST without CSRF token -> 403; bad Origin -> 403
                code, _, _ = self._req(port, "POST", "/api/check", headers={"Cookie": cookie_pair}, body=b"{}")
                self.assertEqual(code, 403)
                code, _, _ = self._req(
                    port, "POST", "/api/check",
                    headers={"Cookie": cookie_pair, "X-SaveBay-Token": httpd.state.csrf_token, "Origin": "http://evil.com"},
                    body=b"{}",
                )
                self.assertEqual(code, 403)

                auth_post = {
                    "Cookie": cookie_pair,
                    "X-SaveBay-Token": httpd.state.csrf_token,
                    "Content-Type": "application/json",
                }

                # 6. Path traversal & forbidden executable open-path -> 403
                code, _, _ = self._req(
                    port, "POST", "/api/open-path", headers=auth_post,
                    body=json.dumps({"path": str(hub.parent.parent)}).encode("utf-8"),
                )
                self.assertEqual(code, 403)
                bat_probe = hub / "bad.bat"
                bat_probe.write_text("echo hi\n", encoding="utf-8")
                code, _, _ = self._req(
                    port, "POST", "/api/open-path", headers=auth_post,
                    body=json.dumps({"path": str(bat_probe)}).encode("utf-8"),
                )
                self.assertEqual(code, 403)
                bat_probe.unlink()

                # 7. Real actions: overview, search, new-project, plasmid inspect, demo, check
                code, _, data = self._req(port, "GET", "/api/overview", headers={"Cookie": cookie_pair})
                self.assertEqual(code, 200, data)
                ov = json.loads(data)
                self.assertTrue(ov["ok"])
                self.assertFalse(ov["demo_installed"])

                code, _, data = self._req(port, "GET", "/api/search?q=1%3A2000", headers={"Cookie": cookie_pair})
                self.assertEqual(code, 200)
                self.assertGreaterEqual(json.loads(data)["total_hits"], 1)

                code, _, data = self._req(
                    port, "POST", "/api/new-project", headers=auth_post,
                    body=json.dumps({"title": "测试课题", "project_id": "test-proj", "goal": "验证控制台"}).encode("utf-8"),
                )
                self.assertEqual(code, 200, data)
                self.assertTrue(json.loads(data)["check_ok"])

                # Verify /api/overview works cleanly WITH populated projects & tracks
                code, _, data = self._req(
                    port, "POST", "/api/new-track", headers=auth_post,
                    body=json.dumps({"project_id": "test-proj", "title": "实验支线", "goal": "测序验证"}).encode("utf-8"),
                )
                self.assertEqual(code, 200, data)
                code, _, data = self._req(port, "GET", "/api/overview", headers={"Cookie": cookie_pair})
                self.assertEqual(code, 200, data)
                ov2 = json.loads(data)
                self.assertEqual(len(ov2["projects"]), 1)
                self.assertEqual(len(ov2["projects"][0]["tracks"]), 1)

                if (hub / "_template" / "demo-project" / "references" / "pDemoVec.gb").is_file():
                    code, _, data = self._req(
                        port, "POST", "/api/tools/plasmid/inspect", headers=auth_post,
                        body=json.dumps({"demo": True}).encode("utf-8"),
                    )
                    self.assertEqual(code, 200, data)
                    parsed = json.loads(data)
                    self.assertIn("<svg", parsed["svg"])
                    self.assertEqual(parsed["report"]["length_bp"], 660)

                # 8. Reopen endpoint issues a fresh one-time nonce
                code, _, data = self._req(
                    port, "POST", "/api/reopen",
                    headers={"X-SaveBay-Reopen": httpd.state.reopen_key, "Content-Type": "application/json"},
                    body=b"{}",
                )
                self.assertEqual(code, 200)
                self.assertTrue(json.loads(data)["boot"])
            finally:
                httpd.shutdown()
                httpd.server_close()
                t.join(timeout=3)

    def test_idle_watchdog_exits_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hub = _make_mini_hub(Path(td).resolve())
            httpd, wd, _ = hub_console.start_server(hub, idle_timeout=0.25, close_grace=0.1, auto_shutdown=True, write_runtime=False)
            t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            t.start()
            t.join(timeout=3.0)
            httpd.server_close()
            self.assertFalse(t.is_alive(), "Idle watchdog failed to shut down server")


class McpAppProtocolTests(unittest.TestCase):
    def test_stdio_jsonrpc_handshake_and_tools(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hub = _make_mini_hub(Path(td).resolve())
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
                {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": mcp_app.APP_URI}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "open_savebay", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "savebay_search", "arguments": {"query": "1:2000"}}},
            ]
            env = dict(os.environ, AGENT_HUB_ROOT=str(hub))
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPT_DIR / "mcp_app.py")],
                input=("\n".join(json.dumps(r) for r in reqs) + "\n").encode("utf-8"),
                capture_output=True,
                env=env,
                timeout=20,
                check=True,
            )
            replies = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
            self.assertEqual(len(replies), 6)
            by_id = {m["id"]: m["result"] for m in replies}

            tools = by_id[2]["tools"]
            self.assertEqual(tools[0]["name"], "open_savebay")
            eps = tools[0]["_meta"]["com.google.antigravity/ui"]["entrypoints"]
            self.assertEqual({e["type"] for e in eps}, {"aux_pane", "global"})
            # All backend tools MUST be hidden from model (app-only -> 0 token bloat)
            for t in tools[1:]:
                self.assertEqual(t["_meta"]["ui"]["visibility"], ["app"])

            self.assertEqual(by_id[3]["resources"][0]["mimeType"], "text/html;profile=mcp-app")
            self.assertIn("SaveBay", by_id[4]["contents"][0]["text"])
            self.assertTrue(by_id[5]["structuredContent"]["ok"])
            self.assertGreaterEqual(by_id[6]["structuredContent"]["total_hits"], 1)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""SaveBay pure-Python stdio MCP App server for Antigravity (zero pip dependencies).

Exposes:
  - One UI entrypoint tool (`open_savebay`) registered in BOTH Antigravity's
    right-side `+` panel (`aux_pane`, with clickable buttons that send commands
    directly into the active chat via `app.sendMessage()`) AND left sidebar
    (`global`, full-page action workbench).
  - App-only backend tools (`_meta.ui.visibility = ["app"]`, completely invisible
    to the AI model -> 0 token overhead): state, full-history search, file preview,
    atomic new-project/new-track scaffolding, 0-token plasmid inspect + SVG map,
    demo toggle, and full-repo health check.
  - UI resource `ui://savebay/app.html` (`text/html;profile=mcp-app`).
"""
from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import check as hub_check
import console as hub_console
import demo as hub_demo
import discover
import scaffold
import search as hub_search

APP_URI = "ui://savebay/app.html"
APP_MIME = "text/html;profile=mcp-app"
SERVER_NAME = "savebay-app"
SERVER_VERSION = "1.5.0"
APP_ONLY_META = {"ui": {"visibility": ["app"]}}


def _resolve_hub_root() -> Path:
    env_root = os.environ.get("AGENT_HUB_ROOT")
    return discover.resolve_root(Path(env_root) if env_root else SCRIPT_DIR)


def _load_ui_html() -> str:
    override = os.environ.get("SAVEBAY_MCP_APP_HTML")
    html_path = Path(override) if override else (SCRIPT_DIR / "mcp_app_ui.html")
    if not html_path.is_file():
        raise FileNotFoundError(f"Missing MCP App UI bundle: {html_path}")
    return html_path.read_text(encoding="utf-8")


def _build_state_payload(root: Path) -> dict[str, object]:
    root_real = root.resolve()
    tool_scan = discover.discover_tools(root_real, 4096)
    projects = scaffold.summarize_projects(root_real)
    return {
        "ok": True,
        "version": SERVER_VERSION,
        "root": root_real.as_posix(),
        "demo_installed": (root_real / hub_demo.DEMO_DIR_NAME).is_dir(),
        "projects": projects,
        "tools": [
            {
                "id": t["id"],
                "code": t.get("code", ""),
                "title": t.get("title") or t["id"],
                "pack": t.get("pack") or t.get("tier") or "",
                "summary": t.get("summary") or "",
                "aliases": t.get("aliases") or [],
            }
            for t in tool_scan.get("tools", [])
        ],
        "shared_files": scaffold.list_shared_files(root_real),
        "recent_outputs": scaffold.list_recent_outputs(root_real, limit=20),
        "timeline": scaffold.list_history_timeline(root_real, limit=20),
        "areas": scaffold.get_allowed_areas(root_real),
    }


def list_tools_spec() -> list[dict[str, object]]:
    return [
        {
            "name": "open_savebay",
            "title": "SaveBay 存档坞",
            "description": "打开 SaveBay 存档坞交互按钮面板（一键接力、选工具干活、存档、新建课题、全库搜坑与本地质粒秒检）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tab": {"type": "string", "description": "Optional initial tab: actions | search | create | plasmid | outputs"},
                },
                "additionalProperties": False,
            },
            "_meta": {
                "ui": {"resourceUri": APP_URI},
                "com.google.antigravity/ui": {
                    "entrypoints": [
                        {"type": "aux_pane", "title": "SaveBay 存档坞", "hideFloatingComposer": True},
                        {"type": "global", "title": "SaveBay 存档坞"},
                    ]
                },
            },
        },
        {
            "name": "savebay_state",
            "title": "Load SaveBay state",
            "description": "App-only: read current SaveBay projects, tools, recent outputs, and timeline.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_search",
            "title": "Search SaveBay knowledge and history",
            "description": "App-only: full-text search across references, _shared, history, done tracks, and QA notes.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "scope": {"type": "string"},
                    "project": {"type": "string"},
                    "regex": {"type": "boolean"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_preview",
            "title": "Preview file excerpt",
            "description": "App-only: safely read +/-20 lines around a matched file line inside SaveBay.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "line": {"type": "integer"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_new_project",
            "title": "Create new SaveBay project",
            "description": "App-only: atomically create a new project card and sibling external workspace folder.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "goal": {"type": "string"},
                    "project_id": {"type": "string"},
                    "workspace": {"type": "string"},
                    "shared_files": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title"],
                "additionalProperties": False,
            },
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_new_track",
            "title": "Create new parallel track",
            "description": "App-only: create a parallel track card and sync PROGRESS.md.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_id": {"type": "string"},
                    "title": {"type": "string"},
                    "goal": {"type": "string"},
                },
                "required": ["project_id", "title"],
                "additionalProperties": False,
            },
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_plasmid_inspect",
            "title": "Inspect plasmid and draw vector SVG",
            "description": "App-only: 0-token local plasmid health inspection and SVG map rendering.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "demo": {"type": "boolean"},
                    "safe_path": {"type": "string"},
                    "filename": {"type": "string"},
                    "content_b64": {"type": "string"},
                },
                "additionalProperties": False,
            },
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_browse",
            "title": "Browse safe workspace files",
            "description": "App-only: list files inside 00_inbox, literature, paper-notes, or project workspaces.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "area": {"type": "string"},
                    "rel": {"type": "string"},
                    "exts": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_demo",
            "title": "Install or clean demo project",
            "description": "App-only: install or safely clean the 1-minute SaveBay demo project.",
            "inputSchema": {
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["install", "clean"]}},
                "required": ["action"],
                "additionalProperties": False,
            },
            "_meta": APP_ONLY_META,
        },
        {
            "name": "savebay_check",
            "title": "Run repository health check",
            "description": "App-only: validate all SaveBay cards, links, frontmatter, and script hygiene.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "_meta": APP_ONLY_META,
        },
    ]


def call_tool(name: str, arguments: dict[str, object] | None) -> dict[str, object]:
    args = arguments if isinstance(arguments, dict) else {}
    root = _resolve_hub_root()

    try:
        if name == "open_savebay":
            state = _build_state_payload(root)
            tab = str(args.get("tab") or "actions")
            state["initial_tab"] = tab
            summary = (
                f"SaveBay 存档坞面板已打开（当前 {len(state['projects'])} 个课题、"
                f"{len(state['tools'])} 个工具、{len(state['recent_outputs'])} 条近期产物）。"
            )
            return {
                "content": [{"type": "text", "text": summary}],
                "structuredContent": state,
            }

        if name == "savebay_state":
            state = _build_state_payload(root)
            return {
                "content": [{"type": "text", "text": "ok"}],
                "structuredContent": state,
            }

        if name == "savebay_search":
            q = str(args.get("query") or "").strip()
            scope = str(args.get("scope") or "all").strip()
            project = str(args.get("project") or "").strip() or None
            regex = bool(args.get("regex", False))
            res = hub_search.search_hub(root, q, project=project, scope=scope, use_regex=regex, limit=25) if q else {
                "query": "", "total_hits": 0, "hits": [],
            }
            payload = {"ok": True, **res}
            return {
                "content": [{"type": "text", "text": f"Found {payload.get('total_hits', 0)} hits."}],
                "structuredContent": payload,
            }

        if name == "savebay_preview":
            raw_path = str(args.get("path") or "").strip()
            line_no = max(1, int(args.get("line") or 1))
            target = hub_console._is_path_allowed_for_read_or_open(root, raw_path, allow_dirs=False)
            if target.stat().st_size > 2 * 1024 * 1024:
                raise ValueError("文件超过 2 MB，请直接打开原文件查看")
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
            start = max(1, line_no - 18)
            end = min(len(lines), line_no + 22)
            payload = {
                "ok": True,
                "path": target.as_posix(),
                "uri": target.as_uri(),
                "name": target.name,
                "focus_line": line_no,
                "lines": [{"line": i, "text": lines[i - 1]} for i in range(start, end + 1)],
            }
            return {
                "content": [{"type": "text", "text": f"Previewed {target.name}"}],
                "structuredContent": payload,
            }

        if name == "savebay_new_project":
            res = scaffold.new_project(
                root=root,
                title=str(args.get("title") or ""),
                goal=str(args.get("goal") or ""),
                project_id=str(args.get("project_id") or "") or None,
                workspace=str(args.get("workspace") or "") or None,
                shared_files=list(args.get("shared_files") or []),
            )
            return {
                "content": [{"type": "text", "text": f"已创建课题 {res['project_id']}"}],
                "structuredContent": res,
            }

        if name == "savebay_new_track":
            res = scaffold.new_track(
                root=root,
                project_id=str(args.get("project_id") or ""),
                title=str(args.get("title") or ""),
                goal=str(args.get("goal") or ""),
            )
            return {
                "content": [{"type": "text", "text": f"已创建支线 {res['track_id']}"}],
                "structuredContent": res,
            }

        if name == "savebay_plasmid_inspect":
            if args.get("demo"):
                demo_gb = root / "_template" / "demo-project" / "references" / "pDemoVec.gb"
                res = scaffold.inspect_plasmid_bytes(root, demo_gb.name, demo_gb.read_bytes())
            elif args.get("safe_path"):
                target = hub_console._is_path_allowed_for_read_or_open(root, str(args["safe_path"]), allow_dirs=False)
                res = scaffold.inspect_plasmid_bytes(root, target.name, target.read_bytes())
            else:
                b64 = str(args.get("content_b64") or "")
                data = base64.b64decode(b64, validate=True)
                res = scaffold.inspect_plasmid_bytes(root, str(args.get("filename") or "plasmid.gb"), data)
            return {
                "content": [{"type": "text", "text": f"已体检质粒 {res['filename']}"}],
                "structuredContent": res,
            }

        if name == "savebay_browse":
            res = scaffold.browse_safe_files(
                root,
                area_id=str(args.get("area") or "inbox"),
                rel_path=str(args.get("rel") or ""),
                exts=list(args.get("exts") or []) or None,
            )
            return {
                "content": [{"type": "text", "text": "ok"}],
                "structuredContent": res,
            }

        if name == "savebay_demo":
            act = str(args.get("action") or "").strip().lower()
            res = hub_demo.install_demo(root) if act == "install" else hub_demo.clean_demo(root)
            payload = {"ok": True, **res}
            return {
                "content": [{"type": "text", "text": f"demo {act} ok"}],
                "structuredContent": payload,
            }

        if name == "savebay_check":
            rep = hub_check.run_check(root, check_scripts=True)
            payload = {"ok": True, "report": rep}
            return {
                "content": [{"type": "text", "text": f"checked {rep.get('files_checked', 0)} files"}],
                "structuredContent": payload,
            }

        return {
            "isError": True,
            "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
            "structuredContent": {"ok": False, "error": f"Unknown tool: {name}"},
        }
    except Exception as exc:
        return {
            "isError": True,
            "content": [{"type": "text", "text": str(exc)}],
            "structuredContent": {"ok": False, "error": str(exc)},
        }


def handle_rpc(msg: dict[str, object]) -> dict[str, object] | None:
    method = str(msg.get("method") or "")
    req_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications have no id and expect no reply
    if req_id is None:
        return None

    try:
        if method == "initialize":
            proto = str(params.get("protocolVersion") or "2025-06-18")
            result: dict[str, object] = {
                "protocolVersion": proto,
                "capabilities": {
                    "tools": {},
                    "resources": {},
                },
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": list_tools_spec()}
        elif method == "tools/call":
            result = call_tool(str(params.get("name") or ""), params.get("arguments"))  # type: ignore[arg-type]
        elif method == "resources/list":
            result = {
                "resources": [
                    {
                        "uri": APP_URI,
                        "name": "SaveBay 存档坞面板",
                        "description": "SaveBay 交互式快捷按钮与工作台界面",
                        "mimeType": APP_MIME,
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            }
        elif method == "resources/templates/list":
            result = {"resourceTemplates": []}
        elif method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri != APP_URI:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32002, "message": f"Resource not found: {uri}"},
                }
            html = _load_ui_html()
            result = {
                "contents": [
                    {
                        "uri": APP_URI,
                        "mimeType": APP_MIME,
                        "text": html,
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32603, "message": str(exc)},
        }


def serve_stdio() -> int:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        raw_line = stdin.readline()
        if not raw_line:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line.decode("utf-8"))
        except Exception:
            continue
        if not isinstance(msg, dict):
            continue
        resp = handle_rpc(msg)
        if resp is not None:
            encoded = (json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            stdout.write(encoded)
            stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve_stdio())

#!/usr/bin/env python3
"""Generate a zero-dependency, self-contained local HTML progress dashboard for SaveBay.

Reads the live SaveBay repository via discover.py (single source of truth) and writes
a standalone offline HTML file outside the git repo (default: ../00_inbox/savebay-dashboard.html).
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import discover  # noqa: E402

TODO_RE = re.compile(r"^\s*[-*]\s*\[([ xX])\]\s+(.+?)\s*$")
RECENT_DONE_RE = re.compile(r"^\s*[-*]\s*\*\*做了什么\*\*[：:]\s*(.+?)\s*$")
RECENT_NEXT_RE = re.compile(r"^\s*[-*]\s*\*\*下次接着做什么\*\*[：:]\s*(.+?)\s*$")


def _extract_card_details(abs_path: Path, max_bytes: int = 24576) -> dict:
    """Safely extract checklist items and latest done/next notes from a card."""
    todos_open: list[str] = []
    todos_done: int = 0
    done_note = ""
    next_note = ""
    try:
        raw = abs_path.read_bytes()[:max_bytes].decode("utf-8-sig", errors="replace")
    except OSError:
        return {"todos_open": [], "todos_done": 0, "done_note": "", "next_note": ""}

    in_fence = False
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m_todo = TODO_RE.match(line)
        if m_todo:
            if m_todo.group(1).lower() == "x":
                todos_done += 1
            else:
                txt = discover.clean_one_liner(m_todo.group(2), max_len=96, keep_code=False)
                if txt and len(todos_open) < 6:
                    todos_open.append(txt)
            continue
        m_done = RECENT_DONE_RE.match(line)
        if m_done:
            done_note = discover.clean_one_liner(m_done.group(1), max_len=160, keep_code=False)
            continue
        m_next = RECENT_NEXT_RE.match(line)
        if m_next:
            next_note = discover.clean_one_liner(m_next.group(1), max_len=140, keep_code=False)
    return {
        "todos_open": todos_open,
        "todos_done": todos_done,
        "done_note": done_note,
        "next_note": next_note,
    }


def _collect_shared_docs(root_real: Path) -> list[dict]:
    shared_dir = root_real / "_shared"
    if not shared_dir.is_dir():
        return []
    docs: list[dict] = []
    try:
        shared_real = shared_dir.resolve(strict=True)
        if not discover.is_within(shared_real, root_real):
            return []
        for entry in sorted(shared_real.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith(".") or not entry.name.lower().endswith(".md"):
                continue
            try:
                rp = entry.resolve(strict=True)
            except OSError:
                continue
            if not discover.is_within(rp, root_real) or not rp.is_file():
                continue
            title = entry.stem
            try:
                head = rp.read_bytes()[:2048].decode("utf-8-sig", errors="replace")
                m = discover.H1_RE.search(head)
                if m:
                    title = discover.clean_one_liner(m.group(1), 60, keep_code=False)
            except OSError:
                pass
            docs.append({
                "name": entry.name,
                "title": title,
                "rel": rp.relative_to(root_real).as_posix(),
                "uri": rp.as_uri(),
            })
    except OSError:
        return []
    return docs


def collect_dashboard_data(root: Path) -> dict:
    root_real = root.resolve(strict=True)
    proj_res = discover.discover(root_real, 65536, cwd=None)
    tool_res = discover.discover_tools(root_real, 4096)
    shared_docs = _collect_shared_docs(root_real)

    enriched_projects: list[dict] = []
    total_active_tracks = 0
    total_open_todos = 0
    total_done_todos = 0
    active_project_count = 0

    for proj in proj_res.get("projects", []):
        p_cards = proj.get("cards", [])
        tracks = [c for c in p_cards if c.get("kind") == "track"]
        prog_card = next((c for c in p_cards if c.get("kind") == "progress"), None)
        is_single = bool(proj.get("is_single_track"))

        if is_single:
            proj_state = prog_card.get("state", "unknown") if prog_card else "unknown"
        else:
            proj_state = "active" if proj.get("active_tracks", 0) > 0 else (
                "paused" if any(t.get("state") == "paused" for t in tracks) else "completed"
            )
        if proj_state == "active":
            active_project_count += 1

        display_cards = [prog_card] if (is_single and prog_card) else tracks
        enriched_tracks: list[dict] = []
        proj_open_todos = 0
        proj_done_todos = 0
        for c in display_cards:
            if not c:
                continue
            abs_p = Path(c["abs_path"])
            extra = _extract_card_details(abs_p) if abs_p.is_file() else {
                "todos_open": [], "todos_done": 0, "done_note": "", "next_note": ""
            }
            if c.get("state") == "active":
                total_active_tracks += 1
            proj_open_todos += len(extra["todos_open"])
            proj_done_todos += extra["todos_done"]
            code = c.get("code") or proj.get("code") or ""
            enriched_tracks.append({
                "id": c.get("id", ""),
                "title": c.get("title") or c.get("id", ""),
                "code": code,
                "handoff_cmd": f"接力 {code}".strip() if code else f"接力 {proj['name']}",
                "state": c.get("state", "unknown"),
                "updated": c.get("display_updated") or c.get("effective_updated") or "",
                "summary": c.get("summary") or "",
                "next": extra["next_note"] or c.get("next") or "",
                "done_note": extra["done_note"],
                "todos_open": extra["todos_open"],
                "todos_done": extra["todos_done"],
                "aliases": c.get("aliases") or [],
                "workspaces": c.get("workspaces") or [],
                "file": c.get("file", ""),
                "uri": c.get("uri", ""),
            })

        total_open_todos += proj_open_todos
        total_done_todos += proj_done_todos
        enriched_projects.append({
            "name": proj["name"],
            "label": proj.get("label") or proj["name"],
            "code": proj.get("code") or "",
            "state": proj_state,
            "is_single": is_single,
            "updated": proj.get("latest_display") or proj.get("latest_updated") or "",
            "progress_uri": prog_card.get("uri", "") if prog_card else "",
            "progress_file": prog_card.get("file", "") if prog_card else "",
            "open_todos": proj_open_todos,
            "done_todos": proj_done_todos,
            "tracks": enriched_tracks,
        })

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "root": root_real.as_posix(),
        "root_name": root_real.name,
        "stats": {
            "projects_total": len(enriched_projects),
            "projects_active": active_project_count,
            "tracks_active": total_active_tracks,
            "tools_total": tool_res.get("tool_count", 0),
            "shared_total": len(shared_docs),
            "todos_open": total_open_todos,
            "todos_done": total_done_todos,
        },
        "projects": enriched_projects,
        "tool_categories": tool_res.get("categories", []),
        "shared": shared_docs,
        "warnings": (proj_res.get("warnings", []) + tool_res.get("warnings", [])),
    }


def render_dashboard_html(data: dict) -> str:
    payload_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    gen_time = html.escape(data["generated_at"])
    root_text = html.escape(data["root"])
    stats = data["stats"]

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SaveBay 存档坞 · 本地进度看板</title>
<style>
:root {{
  --bg: #f6f4ef;
  --surface: #ffffff;
  --surface-soft: #faf9f6;
  --border: #e5e0d5;
  --text: #1c1917;
  --muted: #6b645c;
  --accent: #0f766e;
  --accent-soft: #e6f4f1;
  --amber: #b45309;
  --amber-soft: #fef3c7;
  --green: #15803d;
  --green-soft: #dcfce7;
  --slate: #475569;
  --slate-soft: #f1f5f9;
  --pro: #7c3aed;
  --pro-soft: #f3e8ff;
  --shadow: 0 2px 10px rgba(28, 25, 23, 0.05);
  --radius: 14px;
}}
[data-theme="dark"] {{
  --bg: #111315;
  --surface: #1a1d21;
  --surface-soft: #22262c;
  --border: #2e343d;
  --text: #f3f4f6;
  --muted: #9ca3af;
  --accent: #2dd4bf;
  --accent-soft: rgba(45, 212, 191, 0.14);
  --amber: #fbbf24;
  --amber-soft: rgba(251, 191, 36, 0.15);
  --green: #4ade80;
  --green-soft: rgba(74, 222, 128, 0.14);
  --slate: #cbd5e1;
  --slate-soft: rgba(148, 163, 184, 0.14);
  --pro: #c084fc;
  --pro-soft: rgba(192, 132, 252, 0.16);
  --shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.6;
  -webkit-font-smoothing: antialiased;
}}
.wrap {{
  max-width: 1180px;
  margin: 0 auto;
  padding: 28px 22px 64px;
}}
.topbar {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  margin-bottom: 24px;
}}
.brand {{
  display: flex;
  align-items: center;
  gap: 12px;
}}
.logo {{
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background: linear-gradient(135deg, #0f766e, #0284c7);
  color: #fff;
  font-weight: 800;
  font-size: 19px;
  display: grid;
  place-items: center;
  box-shadow: var(--shadow);
}}
.brand h1 {{
  margin: 0;
  font-size: 22px;
  letter-spacing: -0.02em;
}}
.brand p {{
  margin: 2px 0 0;
  color: var(--muted);
  font-size: 13px;
}}
.actions {{
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}}
.btn {{
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  border-radius: 10px;
  padding: 8px 13px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: transform .12s ease, border-color .15s ease, background .15s ease;
}}
.btn:hover {{ border-color: var(--accent); transform: translateY(-1px); }}
.btn-primary {{
  background: var(--accent);
  color: #fff;
  border-color: transparent;
}}
[data-theme="dark"] .btn-primary {{ color: #0b1615; }}
.stats {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 14px;
  margin-bottom: 24px;
}}
.stat {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px 18px;
  box-shadow: var(--shadow);
}}
.stat-label {{ font-size: 12.5px; color: var(--muted); }}
.stat-value {{ font-size: 28px; font-weight: 800; margin-top: 4px; letter-spacing: -0.02em; }}
.stat-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
.toolbar {{
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 18px;
}}
.search {{
  flex: 1 1 280px;
  max-width: 440px;
  padding: 10px 14px;
  border-radius: 11px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  font-size: 14px;
  outline: none;
}}
.search:focus {{ border-color: var(--accent); }}
.pills {{ display: flex; gap: 8px; flex-wrap: wrap; }}
.pill {{
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--muted);
  border-radius: 999px;
  padding: 6px 14px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}}
.pill.active {{
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
}}
.section-title {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 28px 0 14px;
}}
.section-title h2 {{ margin: 0; font-size: 17px; }}
.section-title span {{ font-size: 13px; color: var(--muted); }}
.grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
  gap: 16px;
}}
.card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 18px;
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  gap: 12px;
}}
.card-head {{
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}}
.card-title {{
  margin: 0;
  font-size: 16.5px;
  font-weight: 700;
}}
.card-meta {{
  font-size: 12px;
  color: var(--muted);
  margin-top: 3px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}}
.badge {{
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}}
.badge-active {{ background: var(--green-soft); color: var(--green); }}
.badge-paused {{ background: var(--amber-soft); color: var(--amber); }}
.badge-completed {{ background: var(--slate-soft); color: var(--slate); }}
.badge-pro {{ background: var(--pro-soft); color: var(--pro); }}
.badge-core {{ background: var(--accent-soft); color: var(--accent); }}
.track {{
  background: var(--surface-soft);
  border: 1px solid var(--border);
  border-radius: 11px;
  padding: 12px 14px;
}}
.track-top {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}}
.code-tag {{
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent);
}}
.track-name {{ font-weight: 700; font-size: 14px; }}
.track-summary {{ margin: 6px 0 0; font-size: 13.5px; color: var(--text); }}
.track-next {{
  margin: 6px 0 0;
  font-size: 12.5px;
  color: var(--muted);
}}
.todo-list {{
  margin: 8px 0 0;
  padding-left: 18px;
  font-size: 12.5px;
  color: var(--muted);
}}
.todo-list li {{ margin: 2px 0; }}
.mini-actions {{
  display: flex;
  gap: 8px;
  margin-top: 9px;
  flex-wrap: wrap;
}}
.mini-btn {{
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  border-radius: 7px;
  padding: 4px 9px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  text-decoration: none;
}}
.mini-btn:hover {{ border-color: var(--accent); color: var(--accent); }}
.empty {{
  background: var(--surface);
  border: 1px dashed var(--border);
  border-radius: var(--radius);
  padding: 36px 24px;
  text-align: center;
}}
.empty h3 {{ margin: 0 0 8px; font-size: 18px; }}
.empty p {{ margin: 0 auto 18px; max-width: 560px; color: var(--muted); font-size: 14px; }}
.cmd-chips {{ display: flex; justify-content: center; gap: 10px; flex-wrap: wrap; }}
.tool-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 12px;
}}
.tool-card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px;
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 8px;
}}
.alias-row {{ display: flex; gap: 6px; flex-wrap: wrap; }}
.alias {{
  font-size: 11.5px;
  background: var(--surface-soft);
  border: 1px solid var(--border);
  color: var(--muted);
  border-radius: 6px;
  padding: 1px 6px;
}}
.shared-bar {{
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}}
.shared-chip {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 8px 13px;
  font-size: 13px;
  color: var(--text);
  text-decoration: none;
  font-weight: 600;
}}
.shared-chip:hover {{ border-color: var(--accent); color: var(--accent); }}
.footer {{
  margin-top: 40px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
  font-size: 12.5px;
  color: var(--muted);
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}}
.toast {{
  position: fixed;
  right: 22px;
  bottom: 22px;
  background: #1c1917;
  color: #fff;
  padding: 10px 16px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 600;
  opacity: 0;
  transform: translateY(10px);
  pointer-events: none;
  transition: opacity .2s ease, transform .2s ease;
  z-index: 99;
}}
.toast.show {{ opacity: 1; transform: translateY(0); }}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div class="brand">
      <div class="logo">SB</div>
      <div>
        <h1>SaveBay 存档坞 · 本地进度看板</h1>
        <p>纯本地离线生成 · 数据目录：{root_text} · 刷新时间：{gen_time}</p>
      </div>
    </div>
    <div class="actions">
      <button class="btn btn-primary" onclick="copyText('接力')">复制「接力」</button>
      <button class="btn" onclick="copyText('存档')">复制「存档」</button>
      <button class="btn" onclick="copyText('工具')">复制「工具」</button>
      <button class="btn" id="themeBtn" onclick="toggleTheme()">切换深色</button>
    </div>
  </header>

  <section class="stats">
    <div class="stat">
      <div class="stat-label">进行中项目</div>
      <div class="stat-value">{stats['projects_active']}</div>
      <div class="stat-sub">共登记 {stats['projects_total']} 个项目</div>
    </div>
    <div class="stat">
      <div class="stat-label">活跃并行支线</div>
      <div class="stat-value">{stats['tracks_active']}</div>
      <div class="stat-sub">支持多窗口互不覆盖</div>
    </div>
    <div class="stat">
      <div class="stat-label">待办进度</div>
      <div class="stat-value">{stats['todos_open']}</div>
      <div class="stat-sub">已完成 {stats['todos_done']} 项待办</div>
    </div>
    <div class="stat">
      <div class="stat-label">按需工具箱</div>
      <div class="stat-value">{stats['tools_total']}</div>
      <div class="stat-sub">共享标准库 {stats['shared_total']} 份</div>
    </div>
  </section>

  <div class="toolbar">
    <input class="search" id="searchInput" type="search" placeholder="搜索项目名、支线、待办、工具或别名..." oninput="renderAll()">
    <div class="pills" id="filterPills">
      <button class="pill active" data-filter="all" onclick="setFilter('all', this)">全部项目</button>
      <button class="pill" data-filter="active" onclick="setFilter('active', this)">进行中</button>
      <button class="pill" data-filter="paused" onclick="setFilter('paused', this)">暂停</button>
      <button class="pill" data-filter="completed" onclick="setFilter('completed', this)">已完成</button>
    </div>
  </div>

  <div class="section-title">
    <h2>项目与并行支线</h2>
    <span id="projCountHint"></span>
  </div>
  <section id="projectsContainer"></section>

  <div class="section-title">
    <h2>按需工具箱（平时不占聊天上下文）</h2>
    <span>点击按钮即可复制口令，直接发给 Claude / Codex / Antigravity</span>
  </div>
  <section id="toolsContainer" class="tool-grid"></section>

  <div class="section-title">
    <h2>跨项目共享标准库（_shared/）</h2>
    <span>多个课题共用同一份参数、口径与避坑清单</span>
  </div>
  <section id="sharedContainer" class="shared-bar"></section>

  <footer class="footer">
    <span>SaveBay（存档坞）· 纯本地零后台 · 重新双击 open_dashboard 即可刷新最新进度</span>
    <span>提示：可直接用 Obsidian 打开当前仓库文件夹进行双向编辑</span>
  </footer>
</div>

<div class="toast" id="toast">已复制</div>

<script>
const DATA = {payload_json};
let currentFilter = "all";

function esc(s) {{
  return String(s || "").replace(/[&<>"']/g, m => ({{
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }}[m]));
}}

function stateMeta(st) {{
  if (st === "active") return {{ label: "进行中", cls: "badge-active" }};
  if (st === "paused") return {{ label: "暂停", cls: "badge-paused" }};
  if (st === "completed") return {{ label: "已完成", cls: "badge-completed" }};
  return {{ label: "未标注", cls: "badge-completed" }};
}}

function showToast(msg) {{
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window.__t);
  window.__t = setTimeout(() => el.classList.remove("show"), 1800);
}}

function copyText(txt) {{
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(txt).then(() => showToast("已复制口令：" + txt)).catch(() => fallbackCopy(txt));
  }} else {{
    fallbackCopy(txt);
  }}
}}

function fallbackCopy(txt) {{
  const ta = document.createElement("textarea");
  ta.value = txt;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
  showToast("已复制口令：" + txt);
}}

function setFilter(val, btn) {{
  currentFilter = val;
  document.querySelectorAll("#filterPills .pill").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  renderAll();
}}

function toggleTheme() {{
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  document.documentElement.setAttribute("data-theme", dark ? "light" : "dark");
  localStorage.setItem("savebay_theme", dark ? "light" : "dark");
  document.getElementById("themeBtn").textContent = dark ? "切换深色" : "切换浅色";
}}

function renderProjects(q) {{
  const wrap = document.getElementById("projectsContainer");
  const hint = document.getElementById("projCountHint");
  const list = DATA.projects.filter(p => {{
    if (currentFilter !== "all" && p.state !== currentFilter) return false;
    if (!q) return true;
    const blob = [p.name, p.label, ...p.tracks.flatMap(t => [t.id, t.title, t.summary, t.next, ...t.todos_open, ...t.aliases])].join(" ").toLowerCase();
    return blob.includes(q);
  }});
  hint.textContent = `显示 ${{list.length}} / ${{DATA.projects.length}} 个项目`;

  if (DATA.projects.length === 0) {{
    wrap.className = "";
    wrap.innerHTML = `
      <div class="empty">
        <h3>你的存档坞还没有项目，1 分钟即可上手！</h3>
        <p>打开任意已挂载的 AI 软件（Antigravity / Claude Code / Codex），发送「接力」创建你的第一个项目；或者先发送「体验示例」加载内置演示课题亲自试一遍。</p>
        <div class="cmd-chips">
          <button class="btn btn-primary" onclick="copyText('体验示例')">复制「体验示例」（1 分钟试玩）</button>
          <button class="btn" onclick="copyText('接力')">复制「接力」（新建我的第一个项目）</button>
        </div>
      </div>`;
    return;
  }}

  if (list.length === 0) {{
    wrap.className = "";
    wrap.innerHTML = `<div class="empty"><h3>没有找到匹配的项目</h3><p>试试清空搜索词或切换上方状态筛选。</p></div>`;
    return;
  }}

  wrap.className = "grid";
  wrap.innerHTML = list.map(p => {{
    const sm = stateMeta(p.state);
    const tracksHtml = p.tracks.map(t => {{
      const tsm = stateMeta(t.state);
      const todosHtml = t.todos_open.length
        ? `<ul class="todo-list">${{t.todos_open.slice(0, 3).map(x => `<li>${{esc(x)}}</li>`).join("")}}</ul>`
        : "";
      const nextHtml = t.next ? `<div class="track-next">下一步：${{esc(t.next)}}</div>` : "";
      return `
        <div class="track">
          <div class="track-top">
            <div>
              ${{t.code ? `<span class="code-tag">${{esc(t.code)}}</span>` : ""}}
              <span class="track-name">${{esc(t.title)}}</span>
            </div>
            <span class="badge ${{tsm.cls}}">${{tsm.label}}</span>
          </div>
          ${{t.summary ? `<p class="track-summary">${{esc(t.summary)}}</p>` : ""}}
          ${{nextHtml}}
          ${{todosHtml}}
          <div class="mini-actions">
            <button class="mini-btn" onclick="copyText('${{esc(t.handoff_cmd)}}')">复制「${{esc(t.handoff_cmd)}}」</button>
            ${{t.uri ? `<a class="mini-btn" href="${{esc(t.uri)}}">打开档案</a>` : ""}}
          </div>
        </div>`;
    }}).join("");

    return `
      <article class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">${{p.code ? `${{esc(p.code)}}. ` : ""}}${{esc(p.label)}}</h3>
            <div class="card-meta">
              <span>目录：${{esc(p.name)}}</span>
              <span>更新：${{esc(p.updated || "未知")}}</span>
              <span>待办：${{p.open_todos}} 未完 / ${{p.done_todos}} 已完</span>
            </div>
          </div>
          <span class="badge ${{sm.cls}}">${{sm.label}}</span>
        </div>
        ${{tracksHtml}}
      </article>`;
  }}).join("");
}}

function renderTools(q) {{
  const wrap = document.getElementById("toolsContainer");
  const flat = [];
  (DATA.tool_categories || []).forEach(cat => {{
    (cat.tools || []).forEach(t => flat.push({{ ...t, catLabel: cat.label }}));
  }});
  const list = flat.filter(t => {{
    if (!q) return true;
    const blob = [t.id, t.title, t.summary, t.catLabel, t.tier, t.pack || "", ...(t.aliases || [])].join(" ").toLowerCase();
    return blob.includes(q);
  }});
  if (list.length === 0) {{
    wrap.innerHTML = `<div class="tool-card"><strong>暂无匹配工具</strong><span style="color:var(--muted);font-size:13px;">把任何标准 SKILL.md 文件夹放入 _tools/custom/ 即可自动识别。</span></div>`;
    return;
  }}
  wrap.innerHTML = list.map(t => {{
    const tierCls = t.tier === "pro" ? "badge-pro" : "badge-core";
    const tierTxt = t.tier === "pro" ? "Pro 进阶" : (t.tier === "custom" ? "自定义扩展" : "科研基础包");
    const quickAlias = (t.aliases && t.aliases.length) ? `用 ${{t.aliases[0]}}` : `工具 ${{t.code}}`;
    return `
      <div class="tool-card">
        <div>
          <div class="track-top">
            <div><span class="code-tag">${{esc(t.code)}}</span> <strong>${{esc(t.title)}}</strong></div>
            <span class="badge ${{tierCls}}">${{tierTxt}}</span>
          </div>
          <p class="track-summary">${{esc(t.summary)}}</p>
        </div>
        <div>
          <div class="alias-row">${{(t.aliases || []).slice(0, 5).map(a => `<span class="alias">${{esc(a)}}</span>`).join("")}}</div>
          <div class="mini-actions">
            <button class="mini-btn" onclick="copyText('${{esc(quickAlias)}}')">复制「${{esc(quickAlias)}}」</button>
            <a class="mini-btn" href="${{esc(t.uri)}}">查看说明</a>
          </div>
        </div>
      </div>`;
  }}).join("");
}}

function renderShared() {{
  const wrap = document.getElementById("sharedContainer");
  if (!DATA.shared || DATA.shared.length === 0) {{
    wrap.innerHTML = `<span style="color:var(--muted);font-size:13px;">暂无共享文档，可在 _shared/ 目录存放跨项目共用参数与避坑规则。</span>`;
    return;
  }}
  wrap.innerHTML = DATA.shared.map(d => `<a class="shared-chip" href="${{esc(d.uri)}}">${{esc(d.title)}} (${{esc(d.name)}})</a>`).join("");
}}

function renderAll() {{
  const q = (document.getElementById("searchInput").value || "").trim().toLowerCase();
  renderProjects(q);
  renderTools(q);
}}

(function init() {{
  const saved = localStorage.getItem("savebay_theme");
  if (saved === "dark") {{
    document.documentElement.setAttribute("data-theme", "dark");
    document.getElementById("themeBtn").textContent = "切换浅色";
  }}
  renderAll();
  renderShared();
}})();
</script>
</body>
</html>
"""


def default_output_path(root_real: Path) -> Path:
    inbox = root_real.parent / "00_inbox"
    if inbox.is_dir():
        return inbox / "savebay-dashboard.html"
    return Path(tempfile.gettempdir()) / "savebay-dashboard.html"


def generate_dashboard(root: Path, out_path: Path | None = None, *, open_browser: bool = False) -> Path:
    root_real = root.resolve(strict=True)
    target = out_path.resolve() if out_path else default_output_path(root_real)
    # Prevent accidentally writing generated HTML inside the SaveBay git repo unless explicitly requested via --out
    if out_path is None and discover.is_within(target, root_real):
        target = Path(tempfile.gettempdir()) / "savebay-dashboard.html"
    data = collect_dashboard_data(root_real)
    html_text = render_dashboard_html(data)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(html_text, encoding="utf-8")
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    if open_browser:
        webbrowser.open(target.as_uri())
    return target


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="SaveBay 工作台兼容入口（默认拉起本地交互动作工作台，--static 导出静态快照）")
    parser.add_argument("--root", type=Path, help="SaveBay 根目录（默认自动定位）")
    parser.add_argument("--out", type=Path, help="静态导出 HTML 路径（默认写入平级 ../00_inbox/savebay-dashboard.html）")
    parser.add_argument("--static", action="store_true", help="仅导出静态 HTML 快照而不启动交互动作工作台")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="打开工作台或静态快照")
    parser.add_argument("--no-open", dest="no_open", action="store_true", help="仅生成静态文件，不打开浏览器")
    parser.set_defaults(open_browser=False)
    args = parser.parse_args(argv)

    root = args.root if args.root else discover.resolve_root(Path(__file__))
    if args.static or args.out is not None or args.no_open:
        out = generate_dashboard(root, args.out, open_browser=(args.open_browser and not args.no_open))
        print(f"[SaveBay 静态快照已更新] {out.as_posix()}")
        return 0
    import console as hub_console

    url = hub_console.launch_console(root, open_browser=True)
    print(f"[SaveBay 本地动作工作台已就绪] {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

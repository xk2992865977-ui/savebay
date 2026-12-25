#!/usr/bin/env python3
"""Shared SaveBay business engine: project/track scaffolding, history timeline,
recent outputs, safe workspace file browser, 0-token plasmid/sequencing tools,
tool ZIP importer, and AI client connection diagnostics.

Pure Python 3.8+ standard library (zero third-party dependencies).
Used by `console.py` (local Action Workbench), `mcp_app.py` (Antigravity native UI),
and directly from AI chats via CLI (`python -B hub-sync/scaffold.py ...`).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import check as hub_check
import discover

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
WS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
WIN_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
RESERVED_PROJECT_IDS = {
    "hub-sync", "mcp", "docs", "scripts", "assets", "build", "dist",
}
SHORTCUT_NAMES = ("sb-relay", "sb-tools", "sb-save", "sb-new", "sb-search")
SKIP_SCAN_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv", ".hub-backups",
    "agent-hub-starter", "build", "dist", ".pytest_cache", ".mypy_cache",
}
OUTPUT_EXT_KINDS = {
    ".html": "网页报告",
    ".htm": "网页报告",
    ".xlsx": "Excel 表格",
    ".svg": "矢量图谱",
    ".dna": "SnapGene 质粒",
    ".gb": "GenBank 序列",
    ".gbk": "GenBank 序列",
    ".pptx": "演示文稿",
    ".pdf": "PDF 文档",
}
SAFE_OPEN_EXTS = {
    ".md", ".txt", ".json", ".svg", ".html", ".htm", ".pdf",
    ".gb", ".gbk", ".dna", ".fasta", ".fa", ".seq", ".xlsx", ".csv", ".tsv", ".pptx", ".png", ".jpg", ".jpeg", ".gif",
}
PLASMID_EXTS = {".dna", ".gb", ".gbk", ".fa", ".fasta", ".seq"}
SEQ_EXTS = {".dna", ".gb", ".gbk", ".fa", ".fasta", ".xlsx"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED = 30 * 1024 * 1024
MAX_ZIP_FILES = 200


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _user_home() -> Path:
    if os.name == "nt":
        env_home = os.environ.get("USERPROFILE") or os.environ.get("HOME")
        if env_home:
            return Path(env_home)
    else:
        env_home = os.environ.get("HOME")
        if env_home:
            return Path(env_home)
    return Path.home()


def validate_project_id(raw: str) -> str:
    val = (raw or "").strip().lower()
    if not ID_RE.fullmatch(val):
        raise ValueError("项目 ID 只能包含小写字母、数字和短横线（1–63 位，且须以字母或数字开头）")
    if val in WIN_RESERVED or val in RESERVED_PROJECT_IDS or val.startswith(("_", ".")):
        raise ValueError(f"项目 ID `{val}` 为系统保留名称，请换一个名称")
    return val


def validate_track_id(raw: str) -> str:
    val = (raw or "").strip().lower()
    if not ID_RE.fullmatch(val):
        raise ValueError("支线 ID 只能包含小写字母、数字和短横线（1–63 位，且须以字母或数字开头）")
    if val in WIN_RESERVED or val.startswith(("_", ".")):
        raise ValueError(f"支线 ID `{val}` 为系统保留名称，请换一个名称")
    return val


def validate_workspace_name(raw: str) -> str:
    val = (raw or "").strip()
    if not WS_RE.fullmatch(val):
        raise ValueError("外置数据目录名只能包含字母、数字、点、下划线和短横线，不能含路径分隔符")
    low = val.lower()
    if low in WIN_RESERVED or low in {".", "..", "agent-hub"} or val.startswith("."):
        raise ValueError(f"目录名 `{val}` 不可用，请换一个名称")
    return val


def slugify_title(title: str, prefix: str = "proj") -> str:
    """Turn a free-form title (Chinese or English) into a clean kebab-case ID."""
    ascii_parts = re.findall(r"[A-Za-z0-9]+", title or "")
    if ascii_parts:
        slug = "-".join(p.lower() for p in ascii_parts)[:42].strip("-")
        if slug and ID_RE.fullmatch(slug) and slug not in WIN_RESERVED and slug not in RESERVED_PROJECT_IDS:
            return slug
    digest = hashlib.sha1(f"{title}-{time.time_ns()}".encode("utf-8")).hexdigest()[:6]
    return f"{prefix}-{datetime.now().strftime('%m%d')}-{digest}"


def list_shared_files(root: Path) -> list[dict[str, str]]:
    """Return available cross-project shared canon files under `_shared/`."""
    root_real = root.resolve()
    shared_dir = root_real / "_shared"
    if not shared_dir.is_dir() or discover.is_link_entry(shared_dir):
        return []
    items: list[dict[str, str]] = []
    for entry in sorted(shared_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file() or entry.suffix.lower() != ".md" or entry.name.lower() == "readme.md":
            continue
        if discover.is_link_entry(entry):
            continue
        title = entry.stem
        try:
            head = entry.read_text(encoding="utf-8", errors="replace")[:2048]
            m = discover.H1_RE.search(head)
            if m:
                title = m.group(1).strip()
        except OSError:
            pass
        items.append({"name": entry.name, "rel": f"_shared/{entry.name}", "title": title})
    return items


def _yaml_quote(value: str) -> str:
    cleaned = re.sub(r"[\r\n]+", " ", str(value or "")).strip()
    escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _format_aliases(aliases: list[str] | None, fallback: list[str]) -> str:
    seen: list[str] = []
    for item in (aliases or []) + fallback:
        token = re.sub(r"[\[\],#\r\n]", "", str(item or "")).strip()
        if token and token not in seen:
            seen.append(token)
    return "[" + ", ".join(seen[:6]) + "]"


def new_project(
    root: Path,
    title: str,
    goal: str = "",
    project_id: str | None = None,
    workspace: str | None = None,
    skip_workspace: bool = False,
    shared_files: list[str] | None = None,
    tools: list[str] | None = None,
    aliases: list[str] | None = None,
) -> dict[str, object]:
    """Atomically scaffold a new SaveBay project + paired external workspace directory."""
    root_real = root.resolve()
    if not discover.valid_root(root_real):
        raise ValueError(f"无效的 SaveBay 根目录：{root_real}")

    title_clean = re.sub(r"[\r\n]+", " ", (title or "")).strip()
    if not title_clean:
        raise ValueError("请填写课题/项目名称")

    pid = validate_project_id(project_id) if (project_id or "").strip() else slugify_title(title_clean, "topic")
    proj_dir = root_real / pid
    if proj_dir.exists() or discover.is_link_entry(proj_dir):
        raise ValueError(f"项目目录 `{pid}/` 已存在，请换一个项目 ID")
    if not discover.is_within(proj_dir.resolve(), root_real):
        raise ValueError("非法项目路径")

    ws_name = ""
    ws_dir: Path | None = None
    if not skip_workspace:
        ws_name = validate_workspace_name(workspace if (workspace or "").strip() else pid)
        ws_dir = (root_real.parent / ws_name).resolve()
        if ws_dir.parent != root_real.parent or ws_dir == root_real:
            raise ValueError("外置工作区必须位于 SaveBay 同级目录且不能指向 SaveBay 自身")

    # Validate selected _shared files
    valid_shared = {item["name"]: item for item in list_shared_files(root_real)}
    chosen_shared = [valid_shared[name] for name in (shared_files or []) if name in valid_shared]

    goal_clean = re.sub(r"[\r\n]+", " ", (goal or "")).strip() or f"启动并推进「{title_clean}」"
    now = _now_str()
    today = _today_str()
    alias_list = _format_aliases(aliases, [pid, title_clean])

    # Build SKILL.md
    if chosen_shared:
        shared_links = "、".join(f"[{s['name']}](../_shared/{s['name']})" for s in chosen_shared)
        shared_line = f"1. **跨课题共享标准档案**：{shared_links}\n"
    else:
        shared_line = ""

    tools_line = ""
    if tools:
        clean_tools = [t.strip() for t in tools if t and ID_RE.fullmatch(t.strip().lower())]
        if clean_tools:
            tools_line = f"tools: [{', '.join(clean_tools)}]\n"

    skill_md = (
        f"---\n"
        f"name: {pid}\n"
        f"{tools_line}"
        f"description: >-\n"
        f"  课题「{title_clean}」的工作流与进度档案（目标：{goal_clean}）。当用户提及该课题或执行接力锁定后使用。\n"
        f"---\n\n"
        f"# {title_clean}\n\n"
        f"## 1. 选定课题后读档\n\n"
        f"接力口令先由 [hub-sync](../hub-sync/SKILL.md) 处理，发现阶段跳过本节。仅在锁定本课题后读取以下文件：\n\n"
        f"0. **仓库总规范**：[AGENTS.md](../AGENTS.md)\n"
        f"{shared_line}"
        f"1. **当前进度与环境状态**：[PROGRESS.md](./PROGRESS.md)\n\n"
        f"## 2. 参考文档索引\n\n"
        f"* *(遇到关键报错、参数定型或长篇参考文档时放进 `./references/` 并在此登记)*\n"
    )

    ws_fm = f"workspace: {ws_name}\n" if ws_name else ""
    ws_desc = f"`../{ws_name}/`（大文件、原始数据与代码工程请一律放这里，不入存档仓）" if ws_name else "（未配置外置目录）"

    progress_md = (
        f"---\n"
        f"id: {pid}\n"
        f"status: active\n"
        f"updated_at: {now}\n"
        f"aliases: {alias_list}\n"
        f"{ws_fm}"
        f"summary: {_yaml_quote(goal_clean)}\n"
        f"---\n\n"
        f"# 课题进度与跨会话接力日志：{title_clean}（PROGRESS）\n\n"
        f"> 本文件用于在多个会话、多台电脑、不同 AI 软件之间同步当前课题进度。\n"
        f"> * **单线课题**：直接在本文件更新待办与「最近一次会话记录」。\n"
        f"> * **多轨并行**：如需拆分并行支线，可通过 SaveBay 新增 `./tracks/<track>.md`。\n\n"
        f"## 基本信息\n"
        f"* **课题名称**：{title_clean}\n"
        f"* **课题状态**：🟢 进行中（{goal_clean}）\n"
        f"* **报错与避坑手册**：*(遇到重要排错经验时新建 `./references/troubleshooting.md`)*\n\n"
        f"## 核心固定参数 / 关键结论（跨会话沿用，请勿覆盖）\n"
        f"* **课题目标**：{goal_clean}\n\n"
        f"## 运行环境与数据位置（跨电脑时注意核对）\n"
        f"* **文档仓库路径**：`agent-hub/{pid}/`\n"
        f"* **本机工作区与大文件目录**：{ws_desc}\n\n"
        f"## 当前阶段与待办\n"
        f"* [ ] 第一步：整理本课题初始资料与关键参数，推进「{title_clean}」\n\n"
        f"## 最近一次会话记录\n"
        f"* **日期**：{today}\n"
        f"* **做了什么**：通过 SaveBay 创建课题「{title_clean}」"
        + (f"及配套外置数据目录 `../{ws_name}/`" if ws_name else "")
        + "。\n"
        f"* **下次接着做什么**：推进第一步待办，并将关键结果沉淀到本档案。\n"
    )

    proj_dir.mkdir(parents=True, exist_ok=False)
    (proj_dir / "references").mkdir(exist_ok=True)
    hub_check.atomic_write_bytes(proj_dir / "SKILL.md", skill_md.encode("utf-8"))
    hub_check.atomic_write_bytes(proj_dir / "PROGRESS.md", progress_md.encode("utf-8"))
    if ws_dir is not None:
        ws_dir.mkdir(parents=True, exist_ok=True)

    check_res = hub_check.run_check(root_real, target_file=proj_dir / "PROGRESS.md", check_scripts=False)
    return {
        "ok": True,
        "project_id": pid,
        "title": title_clean,
        "project_dir": proj_dir.as_posix(),
        "progress_path": (proj_dir / "PROGRESS.md").as_posix(),
        "workspace": ws_name,
        "workspace_dir": ws_dir.as_posix() if ws_dir is not None else "",
        "check_ok": bool(check_res.get("ok")),
        "check_issues": check_res.get("issues", []),
    }


def new_track(
    root: Path,
    project_id: str,
    title: str,
    goal: str = "",
    track_id: str | None = None,
    aliases: list[str] | None = None,
) -> dict[str, object]:
    """Create a parallel track card under `<project>/tracks/<track_id>.md` and sync `PROGRESS.md`."""
    root_real = root.resolve()
    pid = validate_project_id(project_id)
    proj_dir = root_real / pid
    progress_path = proj_dir / "PROGRESS.md"
    if not progress_path.is_file() or discover.is_link_entry(progress_path):
        raise ValueError(f"找不到课题 `{pid}` 的 PROGRESS.md")

    title_clean = re.sub(r"[\r\n]+", " ", (title or "")).strip()
    if not title_clean:
        raise ValueError("请填写支线名称")
    tid = validate_track_id(track_id) if (track_id or "").strip() else slugify_title(title_clean, "track")

    tracks_dir = proj_dir / "tracks"
    track_path = tracks_dir / f"{tid}.md"
    if track_path.exists() or discover.is_link_entry(track_path):
        raise ValueError(f"支线 `{tid}` 已存在，请换一个支线 ID")

    prog_text = progress_path.read_text(encoding="utf-8", errors="replace")
    prog_fm = discover.frontmatter(prog_text)
    ws_name = str(prog_fm.get("workspace") or "").strip()
    ws_fm = f"workspace: {ws_name}\n" if ws_name else ""

    goal_clean = re.sub(r"[\r\n]+", " ", (goal or "")).strip() or f"推进并行支线「{title_clean}」"
    now = _now_str()
    today = _today_str()
    alias_list = _format_aliases(aliases, [tid, title_clean])

    track_md = (
        f"---\n"
        f"id: {tid}\n"
        f"status: active\n"
        f"updated_at: {now}\n"
        f"aliases: {alias_list}\n"
        f"{ws_fm}"
        f"summary: {_yaml_quote(goal_clean)}\n"
        f"---\n\n"
        f"# 并行支线进度卡：{title_clean}（{tid}）\n\n"
        f"> **所属课题总控台**：[PROGRESS.md](../PROGRESS.md)  \n"
        f"> **防冲突原则**：日常推进与 `存档` 仅更新本文件；仅新增全课题共享参数或本支线结项时再同步 `../PROGRESS.md`。\n\n"
        f"* **支线状态**：🟢 进行中（{goal_clean}）\n\n"
        f"## 支线目标与范围\n"
        f"* **目标**：{goal_clean}\n"
        f"* **独立输出目录**："
        + (f"`../../{ws_name}/{tid}/`" if ws_name else "（按需填写独立产出路径）")
        + "\n\n"
        f"## 待办清单\n"
        f"* [ ] 第一步：{goal_clean}\n\n"
        f"## 最近一次会话记录\n"
        f"* **日期**：{today}\n"
        f"* **做了什么**：通过 SaveBay 创建并行支线「{title_clean}」。\n"
        f"* **下次接着做什么**：推进本支线第一步待办。\n"
    )

    tracks_dir.mkdir(parents=True, exist_ok=True)
    with hub_check.FileLock(progress_path):
        hub_check.atomic_write_bytes(track_path, track_md.encode("utf-8"))
        latest_prog = progress_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        row = f"| **`{tid}`**（{title_clean}） | [tracks/{tid}.md](./tracks/{tid}.md) | 🟢 进行中 | {goal_clean} |"
        if f"tracks/{tid}.md" not in latest_prog:
            section_re = re.compile(r"(^##\s+活跃并行支线总览[^\n]*\n)", re.MULTILINE)
            m = section_re.search(latest_prog)
            if m:
                start = m.end()
                nxt = re.search(r"^##\s+", latest_prog[start:], re.MULTILINE)
                end = start + nxt.start() if nxt else len(latest_prog)
                block = latest_prog[start:end]
                lines = [ln for ln in block.splitlines() if "单线推进时可删除本节" not in ln]
                if not any("| :---" in ln or "|---" in ln or "| ---" in ln for ln in lines):
                    lines = [
                        "",
                        "| 支线名 / 快捷接力 | 支线档案 | 状态 | 当前一句话进度 |",
                        "| :--- | :--- | :--- | :--- |",
                    ]
                while lines and not lines[-1].strip():
                    lines.pop()
                lines.append(row)
                lines.append("")
                new_block = "\n".join(lines) + "\n"
                updated_prog = latest_prog[:start] + new_block + latest_prog[end:]
            else:
                insert_block = (
                    "\n## 活跃并行支线总览\n\n"
                    "| 支线名 / 快捷接力 | 支线档案 | 状态 | 当前一句话进度 |\n"
                    "| :--- | :--- | :--- | :--- |\n"
                    f"{row}\n"
                )
                anchor = re.search(r"^##\s+核心固定参数", latest_prog, re.MULTILINE)
                if anchor:
                    updated_prog = latest_prog[:anchor.start()] + insert_block + "\n" + latest_prog[anchor.start():]
                else:
                    updated_prog = latest_prog.rstrip() + "\n" + insert_block
            hub_check.atomic_write_bytes(progress_path, updated_prog.encode("utf-8"))

    check_res = hub_check.run_check(root_real, target_file=track_path, check_scripts=False)
    return {
        "ok": True,
        "project_id": pid,
        "track_id": tid,
        "title": title_clean,
        "track_path": track_path.as_posix(),
        "check_ok": bool(check_res.get("ok")),
        "check_issues": check_res.get("issues", []),
    }


def list_history_timeline(root: Path, limit: int = 30) -> list[dict[str, object]]:
    """Aggregate recent savepoint commits from `<project>/history/*.json` across the hub."""
    root_real = root.resolve()
    entries: list[dict[str, object]] = []
    try:
        children = sorted(root_real.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for child in children:
        if not child.is_dir() or child.name.startswith((".", "_")) or child.name in RESERVED_PROJECT_IDS:
            continue
        if discover.is_link_entry(child):
            continue
        hist_dir = child / "history"
        if not hist_dir.is_dir() or discover.is_link_entry(hist_dir):
            continue
        for jf in hist_dir.glob("*.json"):
            if discover.is_link_entry(jf):
                continue
            try:
                st = jf.stat()
                if st.st_size > 256 * 1024:
                    continue
                data = json.loads(jf.read_text(encoding="utf-8", errors="replace"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            ts = str(data.get("timestamp") or data.get("updated_at") or "").strip()
            entries.append({
                "project": child.name,
                "file": str(data.get("file") or ""),
                "history_path": jf.as_posix(),
                "timestamp": ts or datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "sort_key": (ts, st.st_mtime),
                "summary": str(data.get("summary") or "").strip(),
                "done": str(data.get("done") or "").strip(),
                "next": str(data.get("next") or "").strip(),
                "rev": str(data.get("rev") or "")[:12],
            })
    entries.sort(key=lambda x: x["sort_key"], reverse=True)
    for item in entries:
        item.pop("sort_key", None)
    return entries[: max(1, min(limit, 100))]


def summarize_projects(root_real: Path) -> list[dict[str, object]]:
    """Return normalized project + track summaries from `discover.discover`."""
    scan = discover.discover(root_real, 4096, cwd=root_real)
    projects: list[dict[str, object]] = []
    for p in scan.get("projects", []):
        cards = p.get("cards") or []
        tracks: list[dict[str, object]] = []
        workspaces: list[str] = []
        proj_summary = ""
        proj_state = "active" if int(p.get("active_tracks") or 0) > 0 else "unknown"
        for c in cards:
            for ws in (c.get("workspaces") or []):
                w = str(ws or "").strip()
                if w and w not in workspaces:
                    workspaces.append(w)
            if not proj_summary and c.get("summary"):
                proj_summary = str(c["summary"])
            if c.get("kind") == "track":
                tracks.append({
                    "id": str(c.get("id") or Path(str(c.get("file") or "")).stem),
                    "code": str(c.get("code") or ""),
                    "state": str(c.get("state") or "unknown"),
                    "summary": str(c.get("summary") or ""),
                    "abs_path": str(c.get("abs_path") or ""),
                })
            elif c.get("kind") == "progress" and proj_state == "unknown" and c.get("state"):
                proj_state = str(c["state"])
        first_ws = workspaces[0] if workspaces else ""
        ws_abs = ""
        if first_ws and "/" not in first_ws and "\\" not in first_ws:
            cand = root_real.parent / first_ws
            if cand.is_dir() and not discover.is_link_entry(cand):
                ws_abs = cand.resolve().as_posix()
        projects.append({
            "name": str(p.get("name") or ""),
            "title": str(p.get("label") or p.get("name") or ""),
            "code": str(p.get("code") or ""),
            "state": proj_state,
            "workspace": first_ws,
            "workspaces": workspaces,
            "workspace_abs": ws_abs,
            "dir_abs": (root_real / str(p.get("name") or "")).resolve().as_posix(),
            "progress_abs": (root_real / str(p.get("name") or "") / "PROGRESS.md").resolve().as_posix(),
            "summary": proj_summary,
            "tracks": tracks,
        })
    return projects


def _registered_workspaces(root_real: Path) -> list[tuple[str, Path]]:
    """Return validated sibling workspace directories declared by existing projects."""
    parent = root_real.parent
    seen: set[str] = set()
    result: list[tuple[str, Path]] = []
    for proj in summarize_projects(root_real):
        for ws in (proj.get("workspaces") or []):
            ws_str = str(ws or "").strip()
            if not ws_str or ws_str.lower() in seen:
                continue
            if "/" in ws_str or "\\" in ws_str or ws_str in {".", ".."}:
                continue
            cand = parent / ws_str
            if not cand.is_dir() or discover.is_link_entry(cand):
                continue
            resolved = cand.resolve()
            if resolved.parent != parent or resolved == root_real:
                continue
            seen.add(ws_str.lower())
            result.append((ws_str, resolved))
    return result


def get_allowed_areas(root: Path) -> list[dict[str, str]]:
    """Return safe sibling directories allowed for file browsing and recent output discovery."""
    root_real = root.resolve()
    parent = root_real.parent
    areas: list[dict[str, str]] = []
    seen_paths: set[str] = set()
    for area_id, folder_name, label in (
        ("paper-notes", "paper-notes", "📚 文献笔记 (paper-notes)"),
        ("inbox", "00_inbox", "📥 收件箱 (00_inbox)"),
        ("literature", "literature", "📄 文献目录 (literature)"),
    ):
        cand = parent / folder_name
        if cand.is_dir() and not discover.is_link_entry(cand):
            resolved = cand.resolve()
            if resolved.parent == parent and resolved != root_real:
                seen_paths.add(os.path.normcase(str(resolved)))
                areas.append({"id": area_id, "label": label, "path": resolved.as_posix()})
    for ws_name, resolved in _registered_workspaces(root_real):
        norm = os.path.normcase(str(resolved))
        if norm in seen_paths:
            continue
        seen_paths.add(norm)
        areas.append({"id": f"ws:{ws_name}", "label": f"📁 工作区 ({ws_name})", "path": resolved.as_posix()})
    return areas


def list_recent_outputs(root: Path, limit: int = 25) -> list[dict[str, object]]:
    """Scan paper-notes, 00_inbox, and registered workspaces for recently generated outputs."""
    areas = get_allowed_areas(root)
    hits: list[dict[str, object]] = []
    visited = 0
    max_visit = 4000

    for area in areas:
        base = Path(area["path"])
        area_label = area["label"].split(" ", 1)[-1]
        stack: list[tuple[Path, int]] = [(base, 0)]
        while stack and visited < max_visit:
            cur, depth = stack.pop()
            try:
                it = os.scandir(cur)
            except OSError:
                continue
            with it:
                for entry in it:
                    visited += 1
                    if visited >= max_visit:
                        break
                    name = entry.name
                    if name.startswith(".") or name in SKIP_SCAN_DIRS:
                        continue
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if depth < 3:
                                stack.append((Path(entry.path), depth + 1))
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        ext = Path(name).suffix.lower()
                        if ext not in OUTPUT_EXT_KINDS:
                            continue
                        if name.lower() == "savebay-dashboard.html":
                            continue
                        st = entry.stat(follow_symlinks=False)
                        p = Path(entry.path)
                        rel = p.relative_to(base).as_posix()
                        hits.append({
                            "name": name,
                            "ext": ext,
                            "kind": OUTPUT_EXT_KINDS[ext],
                            "area": area["id"],
                            "rel_label": f"{area_label}/{rel}",
                            "abs_path": p.as_posix(),
                            "size_bytes": st.st_size,
                            "mtime": st.st_mtime,
                            "mtime_str": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        })
                    except OSError:
                        continue
    hits.sort(key=lambda x: x["mtime"], reverse=True)
    return hits[: max(1, min(limit, 80))]


def browse_safe_files(
    root: Path,
    area_id: str = "inbox",
    rel_path: str = "",
    exts: list[str] | None = None,
) -> dict[str, object]:
    """Safely list subdirectories and files inside an allowed sibling area."""
    areas = get_allowed_areas(root)
    area_map = {a["id"]: Path(a["path"]).resolve() for a in areas}
    if not area_map:
        return {"ok": True, "areas": [], "area": "", "rel_path": "", "dirs": [], "files": []}
    if area_id not in area_map:
        area_id = areas[0]["id"]
    base = area_map[area_id]

    rel_clean = (rel_path or "").replace("\\", "/").strip("/")
    target = base if not rel_clean else (base / rel_clean).resolve()
    if not discover.is_within(target, base) or not target.is_dir():
        raise ValueError("目标目录超出允许范围或不存在")

    ext_set = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in (exts or []) if e}
    dirs: list[dict[str, str]] = []
    files: list[dict[str, object]] = []
    try:
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError as exc:
        raise ValueError(f"无法读取目录：{exc}") from exc

    for entry in entries:
        if entry.name.startswith(".") or entry.name in SKIP_SCAN_DIRS or discover.is_link_entry(entry):
            continue
        if entry.is_dir():
            dirs.append({
                "name": entry.name,
                "rel": entry.relative_to(base).as_posix(),
            })
        elif entry.is_file():
            ext = entry.suffix.lower()
            if ext_set and ext not in ext_set:
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            files.append({
                "name": entry.name,
                "ext": ext,
                "rel": entry.relative_to(base).as_posix(),
                "abs_path": entry.resolve().as_posix(),
                "size_bytes": st.st_size,
                "mtime_str": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
    parent_rel = ""
    if target != base:
        p = target.parent.relative_to(base).as_posix()
        parent_rel = "" if p == "." else p
    return {
        "ok": True,
        "areas": areas,
        "area": area_id,
        "base_path": base.as_posix(),
        "rel_path": "" if target == base else target.relative_to(base).as_posix(),
        "parent_rel": parent_rel,
        "dirs": dirs[:80],
        "files": files[:150],
    }


def _sanitize_svg(svg_text: str) -> str:
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", "", svg_text, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"\son[a-z]+\s*=\s*(['\"]).*?\1", "", cleaned, flags=re.IGNORECASE)
    return cleaned


def inspect_plasmid_bytes(root: Path, filename: str, data: bytes) -> dict[str, object]:
    """Run local 0-token plasmid health inspection + SVG map via bundled pure-Python script."""
    if not data:
        raise ValueError("文件内容为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("文件超过 20 MB 上限")
    safe_name = Path(filename or "plasmid.gb").name
    ext = Path(safe_name).suffix.lower()
    if ext not in PLASMID_EXTS:
        raise ValueError(f"不支持的序列格式 `{ext}`，支持：{', '.join(sorted(PLASMID_EXTS))}")

    script = root.resolve() / "_tools" / "core" / "plasmid-cloning" / "scripts" / "plasmid_cloning.py"
    if not script.is_file():
        raise ValueError("未找到内置质粒工具脚本 `_tools/core/plasmid-cloning/scripts/plasmid_cloning.py`")

    with tempfile.TemporaryDirectory(prefix="savebay-plasmid-") as tmp:
        tmp_dir = Path(tmp)
        in_path = tmp_dir / f"input{ext}"
        svg_path = tmp_dir / "map.svg"
        in_path.write_bytes(data)

        proc_json = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(script), "inspect", str(in_path), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if proc_json.returncode != 0:
            err = (proc_json.stderr or proc_json.stdout or "解析失败").strip()
            raise ValueError(f"质粒解析失败：{err[:400]}")

        try:
            report = json.loads(proc_json.stdout)
        except json.JSONDecodeError as exc:
            raise ValueError(f"质粒报告格式异常：{exc}") from exc
        if isinstance(report, dict):
            report["path"] = safe_name

        svg_str = ""
        proc_svg = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(script), "draw-map", str(in_path), "-o", str(svg_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if proc_svg.returncode == 0 and svg_path.is_file():
            raw_svg = svg_path.read_text(encoding="utf-8", errors="replace")
            if "<svg" in raw_svg:
                svg_str = _sanitize_svg(raw_svg)

        return {
            "ok": True,
            "filename": safe_name,
            "report": report,
            "svg": svg_str,
        }


def inspect_sequencing_bytes(root: Path, filename: str, data: bytes) -> dict[str, object]:
    """Run local 0-token sequencing inspection (DNA sequence or vendor .xlsx template)."""
    if not data:
        raise ValueError("文件内容为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("文件超过 20 MB 上限")
    safe_name = Path(filename or "sample.gb").name
    ext = Path(safe_name).suffix.lower()
    if ext not in SEQ_EXTS:
        raise ValueError(f"不支持的文件格式 `{ext}`，支持：{', '.join(sorted(SEQ_EXTS))}")

    script = root.resolve() / "_tools" / "core" / "sequencing-order" / "scripts" / "sequencing_order.py"
    if not script.is_file():
        raise ValueError("未找到内置测序工具脚本 `_tools/core/sequencing-order/scripts/sequencing_order.py`")

    subcmd = "inspect-template" if ext == ".xlsx" else "inspect"
    with tempfile.TemporaryDirectory(prefix="savebay-seq-") as tmp:
        in_path = Path(tmp) / f"input{ext}"
        in_path.write_bytes(data)
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(script), subcmd, str(in_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if proc.returncode != 0:
            raise ValueError(f"测序解析失败：{output[:500]}")
        return {
            "ok": True,
            "filename": safe_name,
            "mode": subcmd,
            "output": output,
        }


def import_tool_zip(root: Path, zip_bytes: bytes, force_id: str | None = None) -> dict[str, object]:
    """Safely validate and extract a SKILL.md tool ZIP into `_tools/custom/<tool_id>/`."""
    root_real = root.resolve()
    if not zip_bytes:
        raise ValueError("上传的 ZIP 文件为空")
    if len(zip_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("工具包 ZIP 超过 20 MB 上限")

    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("不是有效的 .zip 压缩包") from exc

    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if not infos:
            raise ValueError("ZIP 包内没有任何文件")
        if len(infos) > MAX_ZIP_FILES:
            raise ValueError(f"ZIP 包内文件数量超过安全上限（>{MAX_ZIP_FILES}）")

        total_size = 0
        normalized_entries: list[tuple[zipfile.ZipInfo, list[str]]] = []
        for info in infos:
            # Reject symlinks
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"拒绝包含符号链接的条目：{info.filename}")
            raw_name = info.filename.replace("\\", "/")
            if raw_name.startswith("/") or re.match(r"^[A-Za-z]:", raw_name):
                raise ValueError(f"拒绝绝对路径条目：{info.filename}")
            parts = [p for p in raw_name.split("/") if p]
            if not parts or any(p in {".", "..", "__MACOSX", ".git"} for p in parts):
                if "__MACOSX" in parts:
                    continue
                raise ValueError(f"拒绝非法路径条目：{info.filename}")
            total_size += info.file_size
            if total_size > MAX_ZIP_UNCOMPRESSED:
                raise ValueError("解压后体积超过 30 MB 安全上限")
            normalized_entries.append((info, parts))

        if not normalized_entries:
            raise ValueError("ZIP 包内没有有效文件")

        # Detect whether all files share a single top-level directory
        top_dirs = {parts[0] for _, parts in normalized_entries if len(parts) > 1}
        has_root_files = any(len(parts) == 1 for _, parts in normalized_entries)
        strip_prefix = len(top_dirs) == 1 and not has_root_files
        stripped: list[tuple[zipfile.ZipInfo, list[str]]] = []
        wrapper_dir = next(iter(top_dirs)) if strip_prefix else ""
        for info, parts in normalized_entries:
            rel_parts = parts[1:] if strip_prefix else parts
            if rel_parts:
                stripped.append((info, rel_parts))

        skill_entry = next((info for info, parts in stripped if parts == ["SKILL.md"]), None)
        if skill_entry is None:
            raise ValueError("工具包根目录缺少 `SKILL.md` 入口文件，无法识别为 SaveBay 技能工具")

        skill_text = zf.read(skill_entry).decode("utf-8", errors="replace")
        fm = discover.frontmatter(skill_text)
        raw_id = (force_id or "").strip() or str(fm.get("name") or "").strip() or wrapper_dir
        tool_id = validate_project_id(raw_id) if raw_id else slugify_title("custom-tool", "tool")

        # Prevent collision across all tiers
        for tier in discover.TOOL_TIERS:
            if (root_real / "_tools" / tier / tool_id).exists():
                raise ValueError(f"工具 ID `{tool_id}` 已存在于 `_tools/{tier}/`，请先删除或换一个名称")

        dest_dir = (root_real / "_tools" / "custom" / tool_id).resolve()
        custom_root = (root_real / "_tools" / "custom").resolve()
        if not discover.is_within(dest_dir, custom_root):
            raise ValueError("非法安装目标路径")

        dest_dir.mkdir(parents=True, exist_ok=False)
        try:
            for info, rel_parts in stripped:
                out_path = (dest_dir / Path(*rel_parts)).resolve()
                if not discover.is_within(out_path, dest_dir):
                    raise ValueError(f"检测到越界路径：{info.filename}")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(zf.read(info))
        except BaseException:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise

    return {
        "ok": True,
        "tool_id": tool_id,
        "title": str(fm.get("title") or fm.get("name") or tool_id),
        "install_dir": dest_dir.as_posix(),
        "file_count": len(stripped),
    }


def _check_skill_linked(skills_dir: Path, name: str, expected_target: Path) -> bool:
    cand = skills_dir / name
    if not cand.exists() and not cand.is_symlink():
        return False
    try:
        return cand.resolve() == expected_target.resolve()
    except OSError:
        return False


def detect_clients(root: Path) -> list[dict[str, object]]:
    """Inspect installed AI clients on this computer and their SaveBay connection state."""
    root_real = root.resolve()
    home = _user_home()
    hub_sync_dir = root_real / "hub-sync"
    shortcuts_dir = root_real / "_shortcuts"

    def _shortcuts_count(skills_dir: Path) -> int:
        count = 0
        for name in SHORTCUT_NAMES:
            src = shortcuts_dir / name
            if src.is_dir() and _check_skill_linked(skills_dir, name, src):
                count += 1
        return count

    results: list[dict[str, object]] = []

    # 1. Antigravity
    ag_cfg = home / ".gemini" / "config"
    ag_installed = (home / ".gemini").exists()
    ag_skills = ag_cfg / "skills"
    ag_hub = _check_skill_linked(ag_skills, "hub-sync", hub_sync_dir)
    ag_sc = _shortcuts_count(ag_skills)
    ag_hook = False
    hooks_file = ag_cfg / "hooks.json"
    if hooks_file.is_file():
        try:
            ag_hook = "hub-sync-instant" in hooks_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    ag_plugin = (ag_cfg / "plugins" / "savebay" / "plugin.json").is_file()
    ag_mcp = (ag_cfg / "plugins" / "savebay" / "mcp_config.json").is_file()
    if not ag_installed:
        ag_status, ag_detail = "not_installed", "未检测到本机目录 (~/.gemini)"
    elif ag_hub and ag_hook and ag_sc == len(SHORTCUT_NAMES) and ag_plugin and ag_mcp:
        ag_status, ag_detail = "connected", "已完整连接（侧边栏常驻按钮 + 5 个 / 菜单 + 11ms 钩子）"
    elif ag_hub:
        ag_status, ag_detail = "needs_update", f"已连基础入口，建议点一键修复补齐侧边栏按钮与 / 菜单（当前菜单 {ag_sc}/{len(SHORTCUT_NAMES)}）"
    else:
        ag_status, ag_detail = "disconnected", "检测到软件但尚未连接 SaveBay"
    results.append({
        "id": "antigravity",
        "name": "Antigravity (Gemini)",
        "installed": ag_installed,
        "status": ag_status,
        "detail": ag_detail,
        "shortcuts_linked": ag_sc,
        "has_sidebar_app": ag_plugin and ag_mcp,
    })

    # 2. Claude Code
    cc_dir = home / ".claude"
    cc_installed = cc_dir.exists() or bool(shutil.which("claude"))
    cc_skills = cc_dir / "skills"
    cc_hub = _check_skill_linked(cc_skills, "hub-sync", hub_sync_dir)
    cc_sc = _shortcuts_count(cc_skills)
    cc_hook = False
    cc_settings = cc_dir / "settings.json"
    if cc_settings.is_file():
        try:
            txt = cc_settings.read_text(encoding="utf-8", errors="replace")
            cc_hook = ("hub-sync" in txt and "hook.py" in txt) or ("agent-hub" in txt and "enabledPlugins" in txt)
        except OSError:
            pass
    if not cc_installed:
        cc_status, cc_detail = "not_installed", "未检测到本机 Claude Code"
    elif cc_hub and cc_hook and cc_sc == len(SHORTCUT_NAMES):
        cc_status, cc_detail = "connected", "已完整连接（5 个 / 斜杠菜单 + 自动钩子）"
    elif cc_hub:
        cc_status, cc_detail = "needs_update", f"已连基础入口，建议一键更新补齐 5 个 / 菜单（当前 {cc_sc}/{len(SHORTCUT_NAMES)}）"
    else:
        cc_status, cc_detail = "disconnected", "检测到 Claude Code 但尚未连接"
    results.append({
        "id": "claude",
        "name": "Claude Code",
        "installed": cc_installed,
        "status": cc_status,
        "detail": cc_detail,
        "shortcuts_linked": cc_sc,
        "has_cli": bool(shutil.which("claude")),
    })

    # 3. Codex
    cx_dir = home / ".codex"
    cx_installed = cx_dir.exists() or bool(shutil.which("codex"))
    cx_skills = cx_dir / "skills"
    cx_hub = _check_skill_linked(cx_skills, "hub-sync", hub_sync_dir)
    cx_sc = _shortcuts_count(cx_skills)
    if not cx_installed:
        cx_status, cx_detail = "not_installed", "未检测到本机 Codex"
    elif cx_hub and cx_sc == len(SHORTCUT_NAMES):
        cx_status, cx_detail = "connected", "已完整连接（$ 菜单带图标中文快捷项，0 上下文占用）"
    elif cx_hub:
        cx_status, cx_detail = "needs_update", f"已连基础入口，建议一键更新补齐 $ 快捷菜单（当前 {cx_sc}/{len(SHORTCUT_NAMES)}）"
    else:
        cx_status, cx_detail = "disconnected", "检测到 Codex 但尚未连接"
    results.append({
        "id": "codex",
        "name": "Codex (CLI / App)",
        "installed": cx_installed,
        "status": cx_status,
        "detail": cx_detail,
        "shortcuts_linked": cx_sc,
        "has_cli": bool(shutil.which("codex")),
    })

    # 4. DSH / Universal .agents
    agts_dir = home / ".agents" / "skills"
    agts_hub = _check_skill_linked(agts_dir, "hub-sync", hub_sync_dir)
    agts_sc = _shortcuts_count(agts_dir)
    results.append({
        "id": "agents",
        "name": "通用标准目录 (~/.agents)",
        "installed": (home / ".agents").exists(),
        "status": "connected" if (agts_hub and agts_sc == len(SHORTCUT_NAMES)) else ("needs_update" if agts_hub else "disconnected"),
        "detail": f"兼容 Cursor / Windsurf / 其他支持 Agent Skills 标准的客户端（菜单 {agts_sc}/{len(SHORTCUT_NAMES)}）",
        "shortcuts_linked": agts_sc,
    })

    return results


def main(argv: list[str] | None = None) -> int:
    discover.configure_stdio()
    parser = argparse.ArgumentParser(description="SaveBay 共享业务脚手架 CLI")
    parser.add_argument("--root", type=Path, default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_proj = sub.add_parser("new-project", help="原子新建课题与平级外置工作区目录")
    p_proj.add_argument("--title", required=True)
    p_proj.add_argument("--goal", default="")
    p_proj.add_argument("--id", dest="project_id", default="")
    p_proj.add_argument("--workspace", default="")
    p_proj.add_argument("--skip-workspace", action="store_true")
    p_proj.add_argument("--shared", action="append", default=[])
    p_proj.add_argument("--tool", action="append", default=[])
    p_proj.add_argument("--alias", action="append", default=[])

    p_trk = sub.add_parser("new-track", help="为已有课题新增并行支线并同步 PROGRESS.md")
    p_trk.add_argument("--project", required=True)
    p_trk.add_argument("--title", required=True)
    p_trk.add_argument("--goal", default="")
    p_trk.add_argument("--id", dest="track_id", default="")
    p_trk.add_argument("--alias", action="append", default=[])

    sub.add_parser("clients", help="检测各 AI 软件连接状态")
    p_out = sub.add_parser("outputs", help="列出最近生成的产物文件")
    p_out.add_argument("--limit", type=int, default=25)
    p_tl = sub.add_parser("timeline", help="列出近期全库存档时间线")
    p_tl.add_argument("--limit", type=int, default=30)

    args = parser.parse_args(argv)
    try:
        root = discover.resolve_root(args.root if args.root else Path(__file__))
        if args.cmd == "new-project":
            res = new_project(
                root=root,
                title=args.title,
                goal=args.goal,
                project_id=args.project_id or None,
                workspace=args.workspace or None,
                skip_workspace=args.skip_workspace,
                shared_files=args.shared,
                tools=args.tool,
                aliases=args.alias,
            )
        elif args.cmd == "new-track":
            res = new_track(
                root=root,
                project_id=args.project,
                title=args.title,
                goal=args.goal,
                track_id=args.track_id or None,
                aliases=args.alias,
            )
        elif args.cmd == "clients":
            res = {"ok": True, "clients": detect_clients(root)}
        elif args.cmd == "outputs":
            res = {"ok": True, "outputs": list_recent_outputs(root, limit=args.limit)}
        elif args.cmd == "timeline":
            res = {"ok": True, "timeline": list_history_timeline(root, limit=args.limit)}
        else:
            raise ValueError(f"未知子命令：{args.cmd}")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

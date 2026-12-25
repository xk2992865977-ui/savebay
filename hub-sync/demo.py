#!/usr/bin/env python3
"""Install or safely clean up the SaveBay 1-minute interactive demo project.

- `--install`: copies `_template/demo-project/` to `demo-kinase-study/` (renaming SKILL.md.tmpl -> SKILL.md).
- `--clean`: removes `demo-kinase-study/` ONLY if `savebay_demo: true` is confirmed in its PROGRESS.md.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import discover  # noqa: E402

DEMO_DIR_NAME = "demo-kinase-study"


def _is_demo_project(target_dir: Path) -> bool:
    prog = target_dir / "PROGRESS.md"
    if not prog.is_file():
        return False
    try:
        raw = prog.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False
    meta = discover.frontmatter(raw)
    val = str(meta.get("savebay_demo", "")).strip().lower()
    return val in {"true", "1", "yes"}


def install_demo(root: Path) -> Path:
    root_real = root.resolve(strict=True)
    src = root_real / "_template" / "demo-project"
    if not src.is_dir():
        raise FileNotFoundError(f"未找到演示课题模板目录：{src}")
    dest = root_real / DEMO_DIR_NAME
    if dest.exists():
        if _is_demo_project(dest):
            print(f"[提示] 演示课题已存在：{dest.relative_to(root_real).as_posix()}（无需重复安装）")
            return dest
        raise RuntimeError(f"目录 {dest} 已存在且不是 SaveBay 演示课题，已停止覆盖以保护个人数据。")

    shutil.copytree(src, dest)
    tmpl = dest / "SKILL.md.tmpl"
    if tmpl.is_file():
        tmpl.rename(dest / "SKILL.md")

    print(f"[已就绪] 1 分钟体验演示课题已安装至：{dest.relative_to(root_real).as_posix()}")
    print("现在可以打开任意 AI 软件试试这 3 步：")
    print("  1. 输入「接力」查看示例双支线卡片，再回复「1a」锁定克隆支线；")
    print("  2. 输入「工具 克隆 检查 pDemoVec.gb」或「打开看板」体验功能；")
    print("  3. 体验完成后输入「清理演示」即可一键删除本演示课题。")
    return dest


def clean_demo(root: Path) -> bool:
    root_real = root.resolve(strict=True)
    dest = root_real / DEMO_DIR_NAME
    if not dest.exists():
        print("[提示] 当前没有待清理的演示课题。")
        return False
    if dest.is_symlink() or not discover.is_within(dest.resolve(strict=True), root_real):
        raise RuntimeError(f"拒绝清理异常链接目录：{dest}")
    if not _is_demo_project(dest):
        raise RuntimeError(f"目录 {dest} 缺少 savebay_demo 标记，拒绝删除以保护个人项目。")
    shutil.rmtree(dest)
    print(f"[已清理] 演示课题 {DEMO_DIR_NAME}/ 已彻底删除，个人项目不受任何影响。")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SaveBay 1 分钟体验演示课题管理")
    parser.add_argument("--root", type=Path, help="SaveBay 根目录（默认自动定位）")
    act = parser.add_mutually_exclusive_group(required=True)
    act.add_argument("--install", action="store_true", help="安装 1 分钟体验示例课题")
    act.add_argument("--clean", action="store_true", help="安全清理体验示例课题")
    args = parser.parse_args(argv)

    root = args.root if args.root else discover.resolve_root(Path(__file__))
    if args.install:
        install_demo(root)
    else:
        clean_demo(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

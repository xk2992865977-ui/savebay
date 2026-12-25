"""Unit & safety regressions for SaveBay v1.4.0 features:
- Local offline HTML visual dashboard (dashboard.py)
- 1-minute interactive demo project install & safe clean (demo.py)
- Pluggable tool packs & generic agentskills.io SKILL.md compatibility
- New hook triggers (体验示例 / 清理演示 / 打开看板) with strict non-false-trigger guardrails
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import dashboard
import demo
import discover
import hook


def _make_starter_hub(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "AGENTS.md").write_text("# SaveBay\n", encoding="utf-8")
    (root / "_shared").mkdir(parents=True, exist_ok=True)
    (root / "_shared" / "README.md").write_text("# 共享标准库\n", encoding="utf-8")
    (root / "hub-sync").mkdir(parents=True, exist_ok=True)
    (root / "hub-sync" / "SKILL.md").write_text("---\nname: hub-sync\n---\n# hub-sync\n", encoding="utf-8")
    # Minimal demo template
    tmpl = root / "_template" / "demo-project"
    (tmpl / "tracks").mkdir(parents=True, exist_ok=True)
    (tmpl / "references").mkdir(parents=True, exist_ok=True)
    (tmpl / "SKILL.md.tmpl").write_text("---\nname: demo-kinase-study\n---\n# Demo\n", encoding="utf-8")
    (tmpl / "PROGRESS.md").write_text(
        "---\nid: demo-kinase-study\nstatus: active\nsavebay_demo: true\nupdated_at: 2026-12-25 10:00\n"
        "summary: \"演示课题摘要\"\n---\n# 演示课题\n",
        encoding="utf-8",
    )
    (tmpl / "tracks" / "wetlab-cloning.md").write_text(
        "---\nid: wetlab-cloning\nstatus: active\nsavebay_demo: true\nupdated_at: 2026-12-25 10:00\n"
        "summary: \"克隆支线摘要\"\n---\n# 克隆支线\n## 待办清单\n* [x] 已完成1\n* [ ] 待办1\n",
        encoding="utf-8",
    )
    (tmpl / "references" / "pDemoVec.gb").write_text("LOCUS pDemoVec 10 bp DNA circular\n//\n", encoding="utf-8")
    return root.resolve(strict=True)


class SaveBayV14Tests(unittest.TestCase):
    def test_demo_install_and_safe_clean(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hub = _make_starter_hub(Path(td) / "savebay")
            # Initially EMPTY cold-start (demo stays inside _template/)
            cold = discover.discover(hub, 4096)
            self.assertEqual(cold["project_count"], 0)
            card = discover.render_tree(cold)
            self.assertIn("体验示例", card)

            # Install demo
            dest = demo.install_demo(hub)
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertFalse((dest / "SKILL.md.tmpl").exists())
            after = discover.discover(hub, 4096)
            self.assertEqual(after["project_count"], 1)
            self.assertEqual(after["projects"][0]["name"], demo.DEMO_DIR_NAME)

            # Safe clean removes demo cleanly
            self.assertTrue(demo.clean_demo(hub))
            self.assertFalse(dest.exists())
            self.assertFalse(demo.clean_demo(hub))

            # Safety guard: NEVER delete a user-owned folder lacking savebay_demo: true
            dest.mkdir()
            (dest / "PROGRESS.md").write_text("---\nid: demo-kinase-study\nstatus: active\n---\n# Real\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "savebay_demo"):
                demo.clean_demo(hub)
            self.assertTrue(dest.exists())

    def test_dashboard_generates_offline_html_outside_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            hub = _make_starter_hub(base / "savebay")
            inbox = base / "00_inbox"
            inbox.mkdir()

            # 1. Empty starter dashboard
            out_empty = dashboard.generate_dashboard(hub, open_browser=False)
            self.assertEqual(out_empty.parent, inbox)
            self.assertFalse(discover.is_within(out_empty, hub))
            html_empty = out_empty.read_text(encoding="utf-8")
            self.assertIn("SaveBay 存档坞", html_empty)
            self.assertIn("体验示例", html_empty)

            # 2. Populated dashboard with demo project + generic third-party community SKILL.md
            demo.install_demo(hub)
            ext_tool = hub / "_tools" / "custom" / "community-translator"
            ext_tool.mkdir(parents=True)
            (ext_tool / "SKILL.md").write_text(
                "---\nname: community-translator\ndescription: Translate academic drafts cleanly.\n---\n# Community Translator\n",
                encoding="utf-8",
            )
            t_res = discover.discover_tools(hub, 4096)
            self.assertEqual(t_res["tool_count"], 1)
            self.assertEqual(t_res["tools"][0]["id"], "community-translator")
            self.assertEqual(t_res["tools"][0]["pack"], "custom")

            out_full = dashboard.generate_dashboard(hub, open_browser=False)
            html_full = out_full.read_text(encoding="utf-8")
            self.assertIn("demo-kinase-study", html_full)
            self.assertIn("克隆支线摘要", html_full)
            self.assertIn("community-translator", html_full)
            self.assertIn("待办1", html_full)

    def test_v14_hook_triggers_and_guardrails(self) -> None:
        self.assertEqual(hook._parse_user_trigger("体验示例"), ("demo_install", None))
        self.assertEqual(hook._parse_user_trigger("清理演示"), ("demo_clean", None))
        self.assertEqual(hook._parse_user_trigger("打开看板"), ("dashboard", None))
        self.assertEqual(hook._parse_user_trigger("dashboard"), ("dashboard", None))

        # Guardrails: questions & ordinary sentences MUST NOT trigger
        for non_cmd in ("体验示例是什么？", "清理演示会删我的项目吗？", "看板好用吗", "打开看板报错了"):
            self.assertIsNone(hook._parse_user_trigger(non_cmd), non_cmd)

        with mock.patch.dict(os.environ, {"HUB_SYNC_REMIND": "0"}, clear=False):
            r_dash = hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": "打开看板"})
            self.assertIn("console.py --launch", r_dash["hookSpecificOutput"]["additionalContext"])
            r_wb = hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": "打开工作台"})
            self.assertIn("console.py --launch", r_wb["hookSpecificOutput"]["additionalContext"])
            r_demo = hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": "体验示例"})
            self.assertIn("demo.py --install", r_demo["hookSpecificOutput"]["additionalContext"])
            r_clean = hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": "清理演示"})
            self.assertIn("demo.py --clean", r_clean["hookSpecificOutput"]["additionalContext"])
            r_new = hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": "/sb-new 激酶磷酸化"})
            self.assertIn("scaffold.py new-project", r_new["hookSpecificOutput"]["additionalContext"])

        # Cross-client shortcuts & natural-language routing
        self.assertEqual(hook._parse_user_trigger("/sb-relay 1a"), ("handoff", "1a"))
        self.assertEqual(hook._parse_user_trigger("$sb-tools 泛读"), ("tools", "泛读"))
        self.assertEqual(hook._parse_user_trigger("/agent-hub:sb-save"), ("save", None))
        self.assertEqual(hook._parse_user_trigger("/sb-search 甲基化"), ("search", "甲基化"))
        self.assertEqual(hook._parse_user_trigger("帮我泛读这篇论文"), ("use", "泛读 帮我泛读这篇论文"))
        self.assertEqual(hook._parse_user_trigger("帮我填一下生工测序表"), ("use", "测序 帮我填一下生工测序表"))
        self.assertEqual(hook._parse_user_trigger("帮我检查这个质粒读码框"), ("use", "克隆 帮我检查这个质粒读码框"))
        self.assertEqual(hook._parse_user_trigger("帮我做本周组会PPT"), ("use", "ppt 帮我做本周组会PPT"))
        self.assertEqual(hook._parse_user_trigger("今天做到这里帮我存个档"), ("save", None))
        self.assertEqual(hook._parse_user_trigger("我想新建一个课题叫蛋白互作"), ("new_project", "我想新建一个课题叫蛋白互作"))
        # Meta-questions must NOT trigger natural-language routing
        for meta in ("什么是泛读？", "生工测序表怎么用", "解释一下质粒构建原理", "帮我泛读这篇吗？"):
            self.assertIsNone(hook._parse_user_trigger(meta), meta)


if __name__ == "__main__":
    unittest.main()

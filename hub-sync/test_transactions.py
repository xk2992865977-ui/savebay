"""Portable integration checks against disposable hubs."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import check
import discover
import search
from test_check_search import _make_hub, _write_track_project
from test_discover import make_example_hub


class Transactions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = _make_hub(Path(tmp.name).resolve())
        self.progress, self.card = _write_track_project(self.root)
        self.rev = check.compute_rev(self.card.read_bytes())

    def save(self, **kw):
        return check.touch_card(self.card, self.root, expect_rev=self.rev, **kw)

    def test_conflict_preserves_both_todos(self):
        self.save(done="first", next_step="todo-alpha", session="a")
        code, result = self.save(done="second", next_step="todo-beta", on_conflict="merge")
        self.assertEqual(code, 0)
        current = self.card.read_text(encoding="utf8").split("**下次接着做什么**")[-1]
        self.assertIn("todo-alpha", current)
        self.assertIn("todo-beta", current)
        self.assertEqual(self.save(on_conflict="merge", status="done")[0], 3)
        self.assertEqual(check.compute_rev(self.card.read_bytes()), result["rev"])

    def test_history_rollover_and_search(self):
        for i in range(9):
            code, res = self.save(done="record%d" % i, session="s%d" % i,
                                  updated_at="2026-01-%02d 10:00" % (i + 1))
            self.assertEqual(code, 0)
            self.rev = res["rev"]
        self.assertEqual(len(list((self.progress.parent / "history").glob("*.json"))), 9)
        self.assertGreater(search.search_hub(self.root, "record0", scope="history")["total_hits"], 0)
        self.assertNotIn("record0", self.card.read_text(encoding="utf8"))

    def test_recover_after_interrupted_history_commit(self):
        with patch.object(Path, "rename", side_effect=PermissionError()):
            _, res = self.save(done="committed")
        self.assertTrue(res["history_pending"])
        self.rev = res["rev"]
        self.save(done="next")
        folder = self.progress.parent / "history"
        self.assertEqual(len(list(folder.glob("*.json"))), 2)
        self.assertFalse(list(folder.glob("*.pending")))

    def test_body_patch_and_stale_rejection(self):
        edits = [{"old": "Alpha Track", "new": "New Track"}]
        code, res = self.save(patch=edits, summary="changed", done="edited")
        self.assertEqual(code, 0)
        self.assertIn("New Track", self.card.read_text(encoding="utf8"))
        self.assertEqual(self.save(patch=edits, on_conflict="merge")[0], 3)
        self.rev = res["rev"]
        for old in ("status: active", "edited", "missing", "a"):
            with self.assertRaises(ValueError):
                self.save(patch=[{"old": old, "new": "x"}], summary="invalid")
        self.assertEqual(check.compute_rev(self.card.read_bytes()), self.rev)

    def test_live_lock_cannot_expire(self):
        with check.FileLock(self.card) as owner:
            old = time.time() - 90
            os.utime(owner.lock_path, (old, old))
            with self.assertRaises(TimeoutError):
                with check.FileLock(self.card, timeout=.05):
                    self.fail("entered live lock")

    def test_process_exit_releases_lock(self):
        code = ("from check import FileLock; import os,sys; from pathlib import Path; "
                "lock=FileLock(Path(sys.argv[1])); lock.acquire(); os._exit(0)")
        subprocess.run([sys.executable, "-B", "-c", code, str(self.card)],
                       cwd=Path(check.__file__).parent, check=True, timeout=10)
        with check.FileLock(self.card, timeout=.25):
            pass

    def test_nonactive_single(self):
        self.card.unlink()
        for state in ("done", "blocked", "paused"):
            self.progress.write_text("---\nid: demo\nstatus: %s\n---\n# Demo\n" % state, encoding="utf8")
            info = discover.discover(self.root, 4096)
            self.assertIsNone(info["auto_select"])
            self.assertEqual(discover.route_handoff(info)["action"], "SELECT_PROJECT")
            self.assertEqual(discover.route_handoff(info, "1")["action"], "LOCKED")

    def test_cli_project_routes(self):
        demo = make_example_hub(self.root / "sample")
        for query, action in (("demo-team", "SELECT_TRACK"), ("shared-lab", "LOCKED"),
                              ("absent-word", "NO_MATCH"), ("prev", "LOCKED")):
            output = subprocess.check_output([sys.executable, "-B", discover.__file__, "--root",
                str(demo), "--query", query, "--format", "json"])
            self.assertEqual(json.loads(output)["decision"]["action"], action)


    def test_cli_snapshot_and_commit(self):
        cmd = [sys.executable, "-B", check.__file__, "--root", str(self.root)]
        target = str(self.card)
        before = json.loads(subprocess.check_output(cmd + ["--rev", target, "--include-body"]))
        self.assertIn("Alpha Track", before["body"])
        self.assertEqual(self.rev, before["rev"])
        edits = self.root / "pending.json"
        edits.write_text('[{"old":"Alpha Track","new":"New Title"}]')
        touch = cmd + ["--touch", target, "--patch", str(edits), "--summary", "touched"]
        self.assertEqual(subprocess.run(touch, capture_output=True).returncode, 2)
        touch += ["--expect-rev", before["rev"]]
        result = json.loads(subprocess.check_output(touch))
        self.assertTrue(result["ok"])
        self.assertEqual(subprocess.run(touch, capture_output=True).returncode, 3)
        self.assertIn("New Title", self.card.read_text(encoding="utf8"))

    def test_multiline_summary_bom_crlf(self):
        raw = self.card.read_text(encoding="utf8").replace('summary: "初始状态"', "summary: >\n  old line\n  obsolete")
        self.card.write_bytes(raw.replace("\n", "\r\n").encode("utf-8-sig"))
        self.rev = check.compute_rev(self.card.read_bytes())
        self.assertEqual(self.save(summary="new")[0], 0)
        data = self.card.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"obsolete", data)
        self.assertIn(b"\r\n", data)
        self.assertEqual(check.inspect_card(self.card, self.root)["summary"], "new")

    def test_sentinel_patch_and_input_file_touch(self):
        self.card.write_text(
            "---\n"
            "id: alpha\n"
            "status: active\n"
            "updated_at: 2026-12-10 10:00\n"
            'summary: "初始状态"\n'
            "---\n\n"
            "# Alpha Track\n\n"
            "Setext Title\n"
            "===\n"
            "* [ ] item A\n"
            "* [ ] remove me\n"
            "Tail line\n\n"
            "## 最近一次会话记录\n"
            "* **日期**：2026-12-10 10:00\n"
            "* **做了什么**：初始化\n"
            "* **下次接着做什么**：待办\n",
            encoding="utf-8",
        )
        cmd = [sys.executable, "-B", check.__file__, "--root", str(self.root)]
        target = str(self.card)
        rev0 = check.compute_rev(self.card.read_bytes())

        # 1. Zero-escape single-file --input with backticks, quotes, Windows path, LaTeX, Setext ===, delete & tail edit
        req_file = self.root.parent / "save_req.txt"
        req_file.write_text(
            'status: active\n'
            'summary: 更新 `hook.py` 与 "路径" D:\\workspace\\demo\n'
            'done: 完成 `check.py` 升级：含引号 "ok" 与路径 D:\\workspace\\test\n'
            'next: 继续复检\n\n'
            '<<<HUB_OLD>>>  \n'
            'Setext Title\n'
            '===\n'
            '* [ ] item A\n'
            '<<<HUB_NEW>>>\n'
            'Setext Title\n'
            '===\n'
            '* [x] item A (`D:\\workspace\\demo\\a.py`, "quoted", $\\Delta G$)\n'
            '<<<HUB_END>>>\n\n'
            '<<<HUB_OLD>>>\n'
            '* [ ] remove me\n'
            '<<<HUB_NEW>>>\n'
            '<<<HUB_END>>>\n\n'
            '<<<HUB_OLD>>>\n'
            'Tail line\n\n'
            '<<<HUB_NEW>>>\n'
            'Tail line updated\n'
            '<<<HUB_END>>>\n',
            encoding="utf-8",
        )
        out1 = json.loads(subprocess.check_output(
            cmd + ["--touch", target, "--expect-rev", rev0, "--input", str(req_file)]
        ))
        self.assertTrue(out1["ok"])
        self.assertTrue(out1["check_ok"])
        self.assertEqual(out1["check_issues"], [])
        body1 = self.card.read_text(encoding="utf-8")
        self.assertIn(r'* [x] item A (`D:\workspace\demo\a.py`, "quoted", $\Delta G$)', body1)
        self.assertNotIn("remove me", body1)
        self.assertIn("Tail line updated\n## 最近一次会话记录\n", body1)
        self.assertIn('`hook.py`', out1["summary"])
        self.assertIn(r'D:\workspace\demo', out1["summary"])

        # Reject accidental blank required header key like `summary:`
        bad_req = self.root.parent / "bad_req.txt"
        bad_req.write_text("summary:   \ndone: ok\n", encoding="utf-8")
        self.assertEqual(
            subprocess.run(cmd + ["--touch", target, "--expect-rev", out1["rev"], "--input", str(bad_req)], capture_output=True).returncode,
            2,
        )

        # 2. JSON --input with sentinel patch string + explicit CLI flag override
        rev1 = out1["rev"]
        json_req = self.root.parent / "save_req.json"
        json_req.write_text(
            json.dumps(
                {
                    "summary": "from-json",
                    "summary_mode": "append",
                    "done": "json done",
                    "patch": "<<<HUB_OLD>>>\nTail line updated\n<<<HUB_NEW>>>\nTail line v2\n<<<HUB_END>>>\n",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        out2 = json.loads(subprocess.check_output(
            cmd + ["--touch", target, "--expect-rev", rev1, "--input", str(json_req), "--summary", "cli-override"]
        ))
        self.assertTrue(out2["ok"])
        self.assertIn("cli-override", out2["summary"])
        self.assertNotIn("from-json", out2["summary"])
        self.assertIn("Tail line v2", self.card.read_text(encoding="utf-8"))

        # Reject providing patch in BOTH --input and --patch
        dup_patch = self.root.parent / "dup.patch"
        dup_patch.write_text("<<<HUB_OLD>>>\nTail line v2\n<<<HUB_NEW>>>\nx\n<<<HUB_END>>>\n", encoding="utf-8")
        proc_dup = subprocess.run(
            cmd + ["--touch", target, "--expect-rev", out2["rev"], "--input", str(json_req), "--patch", str(dup_patch)],
            capture_output=True,
        )
        self.assertEqual(proc_dup.returncode, 2)

        # 3. --input - reads UTF-8 payload from stdin
        stdin_payload = (
            "summary: 来自标准输入的中文 `stdin`\n"
            "done: stdin 写入成功\n"
            "<<<HUB_OLD>>>\n"
            "Tail line v2\n"
            "<<<HUB_NEW>>>\n"
            "Tail line stdin\n"
            "<<<HUB_END>>>\n"
        ).encode("utf-8")
        proc_stdin = subprocess.run(
            cmd + ["--touch", target, "--expect-rev", out2["rev"], "--input", "-"],
            input=stdin_payload,
            capture_output=True,
            check=True,
        )
        out3 = json.loads(proc_stdin.stdout.decode("utf-8"))
        self.assertTrue(out3["ok"])
        self.assertIn("来自标准输入的中文 `stdin`", out3["summary"])
        self.assertIn("Tail line stdin", self.card.read_text(encoding="utf-8"))

    def test_patch_diagnostics_conflict_context_and_inline_check(self):
        self.card.write_text(
            "---\n"
            "id: alpha\n"
            "status: active\n"
            "updated_at: 2026-12-10 10:00\n"
            'summary: "初始状态"\n'
            "---\n\n"
            "# Alpha Track\n\n"
            "* [ ] target step pDemo21   \n"
            "dup line\n"
            "dup line\n\n"
            "## 最近一次会话记录\n"
            "* **日期**：2026-12-10 10:00\n"
            "* **做了什么**：初始化\n"
            "* **下次接着做什么**：待办\n",
            encoding="utf-8",
        )
        cmd = [sys.executable, "-B", check.__file__, "--root", str(self.root)]
        target = str(self.card)
        rev0 = check.compute_rev(self.card.read_bytes())
        orig_bytes = self.card.read_bytes()

        # 1. Trailing-whitespace-only mismatch across lines -> strictly rejected (never fuzzy-applied) with clear diagnostic
        p_ws = self.root.parent / "ws.patch"
        p_ws.write_text(
            "<<<HUB_OLD>>>\n* [ ] target step pDemo21\ndup line\n<<<HUB_NEW>>>\n* [x] target step pDemo21\ndup line\n<<<HUB_END>>>\n",
            encoding="utf-8",
        )
        r_ws = subprocess.run(cmd + ["--touch", target, "--expect-rev", rev0, "--patch", str(p_ws)], capture_output=True)
        self.assertEqual(r_ws.returncode, 2)
        err_ws = json.loads(r_ws.stderr.decode("utf-8"))
        self.assertEqual(err_ws["patch_error"]["reason"], "not_found")
        self.assertTrue(err_ws["patch_error"]["trailing_whitespace_mismatch"])
        self.assertEqual(err_ws["patch_error"]["trailing_whitespace_line"], 10)
        self.assertEqual(self.card.read_bytes(), orig_bytes)

        # 2. Not found with difflib closest lines
        p_nf = self.root.parent / "nf.patch"
        p_nf.write_text("<<<HUB_OLD>>>\n* [ ] target step pDemo22\n<<<HUB_NEW>>>\nx\n<<<HUB_END>>>\n", encoding="utf-8")
        r_nf = subprocess.run(cmd + ["--touch", target, "--expect-rev", rev0, "--patch", str(p_nf)], capture_output=True)
        self.assertEqual(r_nf.returncode, 2)
        err_nf = json.loads(r_nf.stderr.decode("utf-8"))
        self.assertEqual(err_nf["patch_error"]["edit_index"], 1)
        self.assertEqual(err_nf["patch_error"]["reason"], "not_found")
        self.assertTrue(any(item["line"] == 10 for item in err_nf["patch_error"]["closest_lines"]))

        # 3. Ambiguous match lists exact line numbers
        p_amb = self.root.parent / "amb.patch"
        p_amb.write_text("<<<HUB_OLD>>>\ndup line\n<<<HUB_NEW>>>\nfixed\n<<<HUB_END>>>\n", encoding="utf-8")
        r_amb = subprocess.run(cmd + ["--touch", target, "--expect-rev", rev0, "--patch", str(p_amb)], capture_output=True)
        self.assertEqual(r_amb.returncode, 2)
        err_amb = json.loads(r_amb.stderr.decode("utf-8"))
        self.assertEqual(err_amb["patch_error"]["reason"], "ambiguous")
        self.assertEqual(err_amb["patch_error"]["match_count"], 2)
        self.assertEqual(err_amb["patch_error"]["match_lines"], [11, 12])

        # 4. Unclosed sentinel block -> invalid_format
        p_bad = self.root.parent / "bad.patch"
        p_bad.write_text("<<<HUB_OLD>>>\n# Alpha Track\n<<<HUB_NEW>>>\n# Beta\n", encoding="utf-8")
        r_bad = subprocess.run(cmd + ["--touch", target, "--expect-rev", rev0, "--patch", str(p_bad)], capture_output=True)
        self.assertEqual(r_bad.returncode, 2)
        self.assertEqual(json.loads(r_bad.stderr.decode("utf-8"))["patch_error"]["reason"], "invalid_format")

        # 5. Concurrent conflict (exit 3) with --patch returns compact patch_conflicts and NO full body dump
        code_ok, res_ok = check.touch_card(
            self.card,
            self.root,
            expect_rev=rev0,
            patch=[{"old": "* [ ] target step pDemo21   ", "new": "* [x] target step pDemo21 done"}],
            summary="session A",
        )
        self.assertEqual(code_ok, 0)
        self.assertTrue(res_ok["check_ok"])
        p_stale = self.root.parent / "stale.patch"
        p_stale.write_text("<<<HUB_OLD>>>\n* [ ] target step pDemo21   \n<<<HUB_NEW>>>\n* [x] B\n<<<HUB_END>>>\n", encoding="utf-8")
        r_conf = subprocess.run(cmd + ["--touch", target, "--expect-rev", rev0, "--patch", str(p_stale)], capture_output=True)
        self.assertEqual(r_conf.returncode, 3)
        conf_json = json.loads(r_conf.stdout.decode("utf-8"))
        self.assertTrue(conf_json["conflict"])
        self.assertNotIn("body", conf_json)
        self.assertNotIn("current_body", conf_json)
        self.assertEqual(len(conf_json["patch_conflicts"]), 1)
        self.assertEqual(conf_json["patch_conflicts"][0]["reason"], "not_found")

        # 6. Inline single-card check catches newly introduced broken relative link
        p_broken = self.root.parent / "broken.patch"
        p_broken.write_text(
            "<<<HUB_OLD>>>\n# Alpha Track\n<<<HUB_NEW>>>\n# Alpha Track\nSee [nope](./missing_ref.md)\n<<<HUB_END>>>\n",
            encoding="utf-8",
        )
        out_broken = json.loads(subprocess.check_output(
            cmd + ["--touch", target, "--expect-rev", res_ok["rev"], "--patch", str(p_broken)]
        ))
        self.assertTrue(out_broken["ok"])
        self.assertFalse(out_broken["check_ok"])
        self.assertEqual(out_broken["check_error_count"], 1)
        self.assertEqual(out_broken["check_issues"][0]["code"], "broken_relative_link")

        # 7. --create-frontmatter works together with --patch on a legacy card without frontmatter
        legacy = self.progress.parent / "tracks" / "legacy.md"
        legacy.write_text("# Legacy Track\n\n* [ ] old task\n", encoding="utf-8")
        legacy_rev = check.compute_rev(legacy.read_bytes())
        p_leg = self.root.parent / "leg.patch"
        p_leg.write_text("<<<HUB_OLD>>>\n* [ ] old task\n<<<HUB_NEW>>>\n* [x] old task\n<<<HUB_END>>>\n", encoding="utf-8")
        out_leg = json.loads(subprocess.check_output(
            cmd + [
                "--touch", str(legacy),
                "--expect-rev", legacy_rev,
                "--create-frontmatter",
                "--summary", "migrated",
                "--patch", str(p_leg),
            ]
        ))
        self.assertTrue(out_leg["ok"])
        self.assertEqual(out_leg["frontmatter_updated"], "created")
        self.assertTrue(out_leg["check_ok"])
        leg_text = legacy.read_text(encoding="utf-8")
        self.assertIn("id: legacy", leg_text)
        self.assertIn("* [x] old task", leg_text)

    def test_legacy_artifacts_field_fenced_heading_bom_and_input_strictness(self):
        # 1. P0-02: Legacy card with `关键产物与校验结果` + fenced example `## 最近一次会话记录` + real body after fence
        leg_card = self.progress.parent / "tracks" / "v124_card.md"
        leg_card.write_text(
            "---\n"
            "id: v124_card\n"
            "status: active\n"
            "updated_at: 2026-12-20 10:00\n"
            'summary: "old"\n'
            "---\n\n"
            "# Legacy Card\n\n"
            "```markdown\n"
            "## 最近一次会话记录\n"
            "* **做了什么**：example inside fence\n"
            "```\n\n"
            "Real body after code fence MUST survive.\n\n"
            "## 最近一次会话记录\n"
            "* **日期**：2026-12-20 10:00\n"
            "* **做了什么**：old work\n"
            "* **关键产物与校验结果**：artifact_v1.png (PASS)\n"
            "* **下次接着做什么**：old next\n",
            encoding="utf-8",
        )
        rev_leg = check.compute_rev(leg_card.read_bytes())
        code, res = check.touch_card(
            leg_card,
            self.root,
            expect_rev=rev_leg,
            updated_at="2026-12-25 12:00",
            done="new work",
            next_step="new next",
            summary="updated",
        )
        self.assertEqual(code, 0)
        self.assertTrue(res["committed"])
        after_text = leg_card.read_text(encoding="utf-8")
        self.assertIn("Real body after code fence MUST survive.", after_text)
        self.assertIn("artifact_v1.png (PASS)", after_text)
        self.assertIn("* **做了什么**：new work", after_text)

        # 2. P1-05: Reject empty input, empty JSON fields, and duplicate/normalized-colliding keys
        for bad_raw in (
            "",
            "   \n",
            "{}",
            '{"summary": ""}',
            '{"done": "   "}',
            '{"summary-mode": "replace", "summary_mode": "append"}',
            "done: first\ndone: second\n",
            "summary-mode: replace\nsummary_mode: append\n",
        ):
            with self.assertRaises(ValueError, msg=f"Should reject: {bad_raw!r}"):
                check.parse_touch_input(bad_raw)

        # 3. P1-07: UTF-8 BOM card works identically across touch, single check, full check & discover
        bom_card = self.progress.parent / "tracks" / "bom_full.md"
        bom_card.write_bytes(
            b"\xef\xbb\xbf---\nid: bom_full\nstatus: active\nupdated_at: 2026-12-25 11:00\nsummary: \"bom ok\"\n---\n\n# BOM\n"
        )
        rev_bom = check.compute_rev(bom_card.read_bytes())
        code_b, res_b = check.touch_card(bom_card, self.root, expect_rev=rev_bom, summary="bom updated")
        self.assertEqual(code_b, 0)
        self.assertTrue(res_b["check_ok"], res_b["check_issues"])
        self.assertEqual(res_b["check_warning_count"], 0, res_b["check_issues"])
        disc = discover.discover(self.root, 65536, cwd=None)
        bom_entries = [c for p in disc["projects"] for c in p["cards"] if c["id"] == "bom_full"]
        self.assertEqual(len(bom_entries), 1)
        self.assertEqual(bom_entries[0]["summary"], "bom updated")

        # 4. P1-06 + P2-01 + P2-02: overlap/boundary stale diagnostics, empty tracks/ single-track parity, NUL link safe
        overlap_card = "---\nid: x\nstatus: active\nupdated_at: 2026-12-25 10:00\nsummary: \"x\"\n---\nabcdef\n"
        stale_ov = check._diagnose_patch_conflicts(
            overlap_card, [{"old": "abcd", "new": "1"}, {"old": "cdef", "new": "2"}]
        )
        self.assertEqual(stale_ov[0]["reason"], "overlap")
        self.assertIn("edit_index", stale_ov[0])
        self.assertIn("conflicts_with", stale_ov[0])

        stale_bd = check._diagnose_patch_conflicts(
            overlap_card, [{"old": "abcdef", "new": "## 最近一次会话记录\nfoo"}]
        )
        self.assertEqual(stale_bd[0]["reason"], "boundary")
        self.assertEqual(stale_bd[0]["edit_index"], 1)

        # Empty tracks dir (only template file) is still treated as single-track by single-card check
        empty_proj = self.root / "empty-tracks-proj"
        (empty_proj / "tracks").mkdir(parents=True)
        (empty_proj / "tracks" / "_track.md.tmpl").write_text("# tmpl\n", encoding="utf-8")
        (empty_proj / "PROGRESS.md").write_text("# No FM\n", encoding="utf-8")
        chk_empty = check.run_check(self.root, target_file=empty_proj / "PROGRESS.md")
        self.assertTrue(any(i["code"] == "missing_frontmatter" for i in chk_empty["issues"]))

        # Multiline timestamp injection rejected
        with self.assertRaises(ValueError):
            check.touch_card(self.card, self.root, expect_rev=check.compute_rev(self.card.read_bytes()), updated_at="2026-12-25\n12:30")

        # 5. Round-2 regressions: fenced block inside recent section, >6h legacy artifact retention,
        # unclosed fence boundary guard, nested 3-way overlap, and control-only --input rejection
        fence_card = self.progress.parent / "tracks" / "r2_fence.md"
        fence_card.write_text(
            "---\n"
            "id: r2_fence\n"
            "status: active\n"
            "updated_at: 2026-12-20 10:00\n"
            'summary: "f"\n'
            "---\n\n"
            "# Body\n\n"
            "plain line\n\n"
            "## 最近一次会话记录\n"
            "* **日期**：2026-12-20 10:00\n"
            "* **做了什么**：first\n"
            "* **关键产物与校验结果**：REAL_CHECK\n"
            "* **下次接着做什么**：next1\n\n"
            "```markdown\n"
            "* **关键产物与校验结果**：EXAMPLE_ONLY\n"
            "```\n",
            encoding="utf-8",
        )
        # Save #1 (+2h inside merge window) then Save #2 (+24h outside merge window): REAL_CHECK & fenced block survive both
        c1, r1 = check.touch_card(
            fence_card, self.root, expect_rev=check.compute_rev(fence_card.read_bytes()),
            updated_at="2026-12-20 12:00", done="second", next_step="next2", summary="s1"
        )
        self.assertEqual(c1, 0)
        c2, r2 = check.touch_card(
            fence_card, self.root, expect_rev=r1["rev"],
            updated_at="2026-12-21 12:00", done="third", next_step="next3", summary="s2"
        )
        self.assertEqual(c2, 0)
        f_after = fence_card.read_text(encoding="utf-8")
        self.assertIn("* **关键产物与校验结果**：REAL_CHECK", f_after)
        self.assertIn("```markdown\n* **关键产物与校验结果**：EXAMPLE_ONLY\n```", f_after)

        # Unclosed code fence in body patch must be rejected as boundary violation
        with self.assertRaises(check.PatchError) as cm_unclosed:
            check.patch_body(f_after, [{"old": "plain line", "new": "```markdown\nunclosed"}])
        self.assertEqual(cm_unclosed.exception.details["reason"], "boundary")
        self.assertEqual(cm_unclosed.exception.details["edit_index"], 1)

        # Nested 3-way overlap reports BOTH 2 vs 1 AND 3 vs 1
        nested_text = "---\nid: n\nstatus: active\nupdated_at: 2026-12-25 10:00\nsummary: \"n\"\n---\nabcdefgh\n"
        ov_all = check._diagnose_patch_conflicts(
            nested_text, [{"old": "abcdefgh", "new": "1"}, {"old": "bc", "new": "2"}, {"old": "ef", "new": "3"}]
        )
        self.assertEqual(len(ov_all), 2)
        self.assertEqual({x["edit_index"] for x in ov_all}, {2, 3})

        # Control-only --input payloads rejected by CLI (exit 2)
        for bad_in in ('{"on_conflict": "merge"}', '{"summary": null, "session": "a"}'):
            inp_f = self.root.parent / "bad_ctrl.json"
            inp_f.write_text(bad_in, encoding="utf-8")
            rc_bad = check.main([
                "--root", str(self.root), "--touch", str(fence_card),
                "--expect-rev", r2["rev"], "--input", str(inp_f),
            ])
            self.assertEqual(rc_bad, 2, bad_in)

    def test_fence_attribution_and_final_session_guard(self):
        body = "---\nid: x\nstatus: active\n---\nabcdefgh\nxyz\n"
        for suffix in ("", "\n## 最近一次会话记录\n* **做了什么**：old\n"):
            for marker in ("~~~", "\x60\x60\x60python"):
                original = body + suffix
                self.card.write_bytes(original.encode())
                self.rev = check.compute_rev(self.card.read_bytes())
                patches = [dict(old="abcdefgh", new=marker), dict(old="xyz", new="other")]
                for edits, idx in ((patches, 1), (patches[::-1], 2)):
                    with self.assertRaises(check.PatchError) as caught:
                        self.save(patch=edits, done="hidden")
                    self.assertEqual(caught.exception.details, {"reason": "boundary", "edit_index": idx})
                    self.assertEqual(self.card.read_bytes(), original.encode())
        closed = body + "~~~python\npass\n~~~\n"
        issues = check._diagnose_patch_conflicts(closed, [dict(old="pass\n~~~", new="pass"), patches[1]])
        self.assertEqual(issues[0]["edit_index"], 1)
        for original in (body, body + "~~~\n"):
            self.card.write_bytes(original.encode())
            self.rev = check.compute_rev(self.card.read_bytes())
            with self.assertRaises(check.PatchError):
                if original == body:
                    with patch.object(check, "update_recent_session_log", return_value=(original, False)):
                        self.save(done="missing")
                else:
                    self.save(done="hidden")
        self.assertFalse((self.progress.parent / "history").exists())

    def test_effective_tracks_use_discovery_policy(self):
        folder = self.card.parent
        self.card.unlink()
        for name in ("_template.md", ".hidden.md"):
            (folder / name).write_bytes(b"ignore")
        outside = self.root.parent / "outside.md"
        outside.write_bytes(b"data")
        try:
            (folder / "external.md").symlink_to(outside)
            (folder / "broken.md").symlink_to(folder / "missing")
        except OSError:
            # Simulate link resolution on systems without symlink privileges.
            ext = folder / "external.md"
            if not ext.exists():
                ext.write_bytes(b"data")
                with patch.object(discover, "is_link_entry", return_value=True), patch.object(Path, "resolve", return_value=outside):
                    self.assertFalse(check._has_effective_tracks(folder.parent))
                ext.unlink()
        self.assertFalse(check._has_effective_tracks(folder.parent))
        self.card.write_bytes(b"ok")
        with patch.object(Path, "open", side_effect=PermissionError):
            self.assertFalse(check._has_effective_tracks(folder.parent))
        self.assertTrue(check._has_effective_tracks(folder.parent))

    def test_merged_null_create_and_committed_diagnostics(self):
        payload = self.root.parent / "fields.json"
        args = ["--root", str(self.root), "--touch", str(self.card), "--expect-rev", self.rev, "--input", str(payload)]
        for raw in ('{"create_frontmatter":true}', '{"summary":null}', '{"summary":null,"preserve_recent":true}'):
            payload.write_bytes(raw.encode())
            self.assertEqual(check.main(args), 2)
            self.assertEqual(self.rev, check.compute_rev(self.card.read_bytes()))
        payload.write_bytes(b'{"summary":null}')
        self.assertEqual(check.main(args + ["--done", "abc"]), 0)
        self.assertIn("abc", self.card.read_text(encoding="utf-8"))
        self.rev = check.compute_rev(self.card.read_bytes())
        rc, result = self.save(done="[bad](missing.md)")
        self.assertEqual(rc, 0)
        self.assertTrue(result["committed"])
        self.assertFalse(result["check_ok"])
        self.assertIn("broken_relative_link", [x["code"] for x in result["check_issues"]])
        self.rev = result["rev"]
        with patch.object(check, "_run_card_check_text", side_effect=RuntimeError("diagnostic")):
            rc, result = self.save(done="saved")
        self.assertEqual((rc, result["committed"], result["check_ok"], result["check_error"]),
                         (0, True, False, "diagnostic"))

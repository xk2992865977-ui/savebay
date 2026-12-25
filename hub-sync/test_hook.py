#!/usr/bin/env python3
"""Comprehensive tests for dual-protocol hook.py (Antigravity + Claude Code), reminders, drift & root pointer."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import check
import discover
import hook


def _make_hub(base: Path) -> tuple[Path, Path]:
    base.mkdir(parents=True, exist_ok=True)
    (base / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
    (base / "_shared").mkdir(parents=True, exist_ok=True)
    (base / "_shared" / "README.md").write_text("# Shared\n", encoding="utf-8")
    (base / "hub-sync").mkdir(parents=True, exist_ok=True)
    (base / "hub-sync" / "SKILL.md").write_text("# hub-sync\n", encoding="utf-8")
    pdir = base / "proj-a"
    (pdir / "tracks").mkdir(parents=True, exist_ok=True)
    (pdir / "SKILL.md").write_text("# proj-a\n", encoding="utf-8")
    (pdir / "PROGRESS.md").write_text("# Proj A\n* **课题名称**：课题 A\n- [t1](./tracks/t1.md)\n", encoding="utf-8")
    t1 = pdir / "tracks" / "t1.md"
    t1.write_text(
        "---\nid: t1\nstatus: active\nupdated_at: 2026-12-10 20:00\nsummary: \"初始进展\"\n---\n# T1\n",
        encoding="utf-8",
    )
    # Dot-prefixed files/dirs should be completely ignored by discover.py
    (base / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (base / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
    (pdir / "tracks" / ".autosave.md").write_text("# ignored\n", encoding="utf-8")
    return base, t1


class RootPointerAndDotfileTests(unittest.TestCase):
    def test_root_pointer_and_dot_exclusion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, _t1 = _make_hub(Path(td) / "agent-hub")
            # Discover ignores .claude-plugin and .autosave.md
            res = discover.discover(root, 4096)
            self.assertEqual(res["project_count"], 1)
            self.assertEqual(res["track_count"], 1)
            self.assertEqual(res["warnings"], [])

            # Fake script placed in global plugin cache outside agent-hub
            fake_plugin_script = Path(td) / "plugin-cache" / "hub-sync" / "discover.py"
            fake_plugin_script.parent.mkdir(parents=True, exist_ok=True)
            fake_plugin_script.write_text("# stub\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"AGENT_HUB_ROOT": str(root)}):
                resolved = discover.resolve_root(fake_plugin_script)
                self.assertEqual(resolved, root.resolve(strict=True))

            # Fallback via ~/.config/agent-hub/root pointer when env var unset
            fake_home = Path(td) / "fake-home"
            ptr = fake_home / ".config" / "agent-hub" / "root"
            ptr.parent.mkdir(parents=True, exist_ok=True)
            ptr.write_text(root.as_posix() + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"AGENT_HUB_ROOT": ""}):
                with mock.patch.object(Path, "home", return_value=fake_home):
                    resolved2 = discover.resolve_root(fake_plugin_script)
                    self.assertEqual(resolved2, root.resolve(strict=True))


class DualProtocolHookTests(unittest.TestCase):
    def test_antigravity_followup_byte_fastpath_and_minus_S(self) -> None:
        """Verify python -B -S execution and 0-import fast exit for invocationNum >= 1."""
        hook_py = Path(SCRIPT_DIR) / "hook.py"
        payload = json.dumps({"invocationNum": 2, "lastUserInput": "接力"}).encode("utf-8")
        proc = subprocess.run(
            [sys.executable, "-B", "-S", str(hook_py)],
            input=payload,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        self.assertEqual(proc.stdout.strip(), b"{}")

        # Real handoff query under -B -S returns non-empty injectSteps with zero metadata
        payload0 = json.dumps({"invocationNum": 0, "lastUserInput": "<USER_REQUEST>\n接力\n</USER_REQUEST>"}).encode("utf-8")
        proc0 = subprocess.run(
            [sys.executable, "-B", "-S", str(hook_py)],
            input=payload0,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc0.returncode, 0, proc0.stderr.decode("utf-8", errors="replace"))
        out0 = json.loads(proc0.stdout.decode("utf-8"))
        self.assertIn("injectSteps", out0)
        step = out0["injectSteps"][0]["systemMessage"]
        self.assertNotIn("metadata", step)
        # A live hub with one active target returns a lock instead of a menu.
        target = discover.discover(Path(SCRIPT_DIR).parent, 4096)["auto_select"]
        self.assertIn(target["file"] if target else "<CARD>", step["systemMessage"])

        # Search trigger under -B -S returns search card directly
        payload_search = json.dumps({"invocationNum": 0, "lastUserInput": "检索 ScrubInternalFields"}).encode("utf-8")
        proc_s = subprocess.run(
            [sys.executable, "-B", "-S", str(hook_py)],
            input=payload_search,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc_s.returncode, 0)
        out_s = json.loads(proc_s.stdout.decode("utf-8"))
        self.assertIn("ScrubInternalFields", out_s["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_antigravity_reminder_lifecycle_and_drift_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, track = _make_hub(Path(td) / "agent-hub")
            art_dir = Path(td) / "artifacts"
            transcript = Path(td) / "transcript.jsonl"
            transcript.write_text("", encoding="utf-8")

            with mock.patch.object(hook, "_resolve_root_safe", return_value=(root.resolve(strict=True), discover)):
                with mock.patch.dict(
                    os.environ,
                    {"HUB_SYNC_REMIND_TURNS": "3", "HUB_SYNC_REMIND_COOLDOWN": "3", "HUB_SYNC_REMIND_STEPS": "25"},
                ):
                    def send(text: str, steps: int = 0) -> dict:
                        return hook.handle_payload(
                            {
                                "hookEventName": "PreInvocation",
                                "invocationNum": 0,
                                "initialNumSteps": steps,
                                "conversationId": "conv-1",
                                "artifactDirectoryPath": str(art_dir),
                                "transcriptPath": str(transcript),
                                "lastUserInput": f"<USER_REQUEST>\n{text}\n</USER_REQUEST>",
                            }
                        )

                    # 1. Unbound normal session with heavy edit/command work & high steps -> 100% silent!
                    with transcript.open("a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps(
                                {
                                    "type": "PLANNER_RESPONSE",
                                    "created_at": "2026-12-10T11:55:00Z",
                                    "tool_calls": [
                                        {"name": "edit_file", "args": {"Path": json.dumps(str(Path(td) / "code.py"))}},
                                        {"name": "run_command", "args": {"CommandLine": "python -c \"print(1)\""}},
                                    ],
                                }
                            )
                            + "\n"
                        )
                    for i in range(8):
                        self.assertEqual(send(f"普通对话 {i}", steps=100), {})

                    # 2. Bind track card via read_file (no edits yet) -> resets prior turn/work/step baselines!
                    with transcript.open("a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps(
                                {
                                    "type": "PLANNER_RESPONSE",
                                    "created_at": "2026-12-10T12:00:00Z",
                                    "tool_calls": [
                                        {"name": "read_file", "args": {"Path": json.dumps(track.as_posix())}},
                                    ],
                                }
                            )
                            + "\n"
                        )

                    # Turn 1 after binding (steps=100) -> silent even with high historical steps
                    self.assertEqual(send("绑卡第 1 轮", steps=100), {})
                    # Turn 2 after binding (steps=130, delta_steps=30 >= 25, but work_events=0) -> silent!
                    self.assertEqual(send("绑卡第 2 轮", steps=130), {})
                    # Turn 3 after binding (turns_since_save=3 >= 3) -> fires reminder!
                    r_fire = send("继续分析", steps=130)
                    self.assertIn("injectSteps", r_fire)
                    msg = r_fire["injectSteps"][0]["systemMessage"]["systemMessage"]
                    self.assertIn("轮数自检存档提醒", msg)
                    self.assertIn("proj-a/tracks/t1.md", msg)

                    # Cooldown turns -> silent!
                    self.assertEqual(send("接着做 1", steps=130), {})
                    self.assertEqual(send("接着做 2", steps=130), {})

                    # 3. Simulate ANOTHER parallel session modifying track card on disk (+5s newer mtime)
                    cur_st = track.stat()
                    os.utime(track, ns=(cur_st.st_atime_ns, cur_st.st_mtime_ns + 5_000_000_000))

                    # User types `存档` in THIS session -> hook catches external drift and injects merge warning!
                    r_save = send("存档", steps=130)
                    self.assertIn("injectSteps", r_save)
                    save_msg = r_save["injectSteps"][0]["systemMessage"]["systemMessage"]
                    self.assertIn("并发存档防覆盖提醒", save_msg)
                    self.assertIn("proj-a/tracks/t1.md", save_msg)

                    # Verify state lives strictly in artifactDirectoryPath/scratch and NOT in agent-hub
                    self.assertTrue((art_dir / "scratch" / ".hub_sync_state.json").is_file())
                    self.assertEqual([p.name for p in root.rglob(".hub_sync_state.json")], [])

                    # After save, turns_since_save was reset -> next 2 turns stay silent!
                    self.assertEqual(send("新任务 1", steps=130), {})
                    self.assertEqual(send("新任务 2", steps=130), {})

                    # Simulate THIS session saving via edit_file on track card -> resets again!
                    with transcript.open("a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps(
                                {
                                    "type": "PLANNER_RESPONSE",
                                    "tool_calls": [
                                        {"name": "edit_file", "args": {"Path": json.dumps(track.as_posix())}},
                                    ],
                                }
                            )
                            + "\n"
                        )
                    self.assertEqual(send("写完之后第 1 轮", steps=135), {})

                    # Fast step trigger: edit_file + delta_steps >= 25 triggers on turn 2 (< remind_turns=3)
                    with transcript.open("a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps(
                                {
                                    "type": "PLANNER_RESPONSE",
                                    "tool_calls": [
                                        {"name": "edit_file", "args": {"Path": json.dumps(str(Path(td) / "code.py"))}},
                                    ],
                                }
                            )
                            + "\n"
                        )
                    r_step = send("大步推进", steps=165)
                    self.assertIn("injectSteps", r_step)
                    self.assertIn("轮数自检存档提醒", r_step["injectSteps"][0]["systemMessage"]["systemMessage"])

                    # Self-save via edit_file on track card resets counters again
                    with transcript.open("a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps(
                                {
                                    "type": "PLANNER_RESPONSE",
                                    "tool_calls": [
                                        {"name": "edit_file", "args": {"Path": json.dumps(track.as_posix())}},
                                    ],
                                }
                            )
                            + "\n"
                        )
                    self.assertEqual(send("再次自存档后第 1 轮", steps=170), {})

    def test_save_turn_indirect_wrapper_resets_counters_without_blocking_later_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, track = _make_hub(Path(td) / "agent-hub")
            art_dir = Path(td) / "artifacts_save_wrap"
            transcript = Path(td) / "transcript_wrap.jsonl"
            transcript.write_text("", encoding="utf-8")

            with mock.patch.object(hook, "_resolve_root_safe", return_value=(root.resolve(strict=True), discover)):
                with mock.patch.dict(
                    os.environ,
                    {"HUB_SYNC_REMIND_TURNS": "6", "HUB_SYNC_REMIND_COOLDOWN": "6", "HUB_SYNC_REMIND_STEPS": "25"},
                ):
                    def send(text: str, steps: int) -> dict:
                        return hook.handle_payload(
                            {
                                "hookEventName": "PreInvocation",
                                "invocationNum": 0,
                                "initialNumSteps": steps,
                                "conversationId": "conv-wrap",
                                "artifactDirectoryPath": str(art_dir),
                                "transcriptPath": str(transcript),
                                "lastUserInput": f"<USER_REQUEST>\n{text}\n</USER_REQUEST>",
                            }
                        )

                    # Bind track card first
                    with transcript.open("a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps(
                                {
                                    "type": "PLANNER_RESPONSE",
                                    "created_at": "2026-12-15T14:00:00Z",
                                    "tool_calls": [
                                        {"name": "read_file", "args": {"Path": json.dumps(track.as_posix())}},
                                    ],
                                }
                            )
                            + "\n"
                        )
                    self.assertEqual(send("已接力开始工作", steps=10), {})

                    # User triggers explicit `存档`
                    r_save = send("存档", steps=15)
                    self.assertIn("injectSteps", r_save)

                    # Save turn executes via an indirect wrapper script (no literal `check.py --touch`),
                    # generating scratch write_file + run_command + +35 steps and updating `track` on disk.
                    with transcript.open("a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps(
                                {
                                    "type": "PLANNER_RESPONSE",
                                    "created_at": "2026-12-15T14:05:00Z",
                                    "tool_calls": [
                                        {"name": "read_file", "args": {"Path": json.dumps(track.as_posix())}},
                                        {"name": "write_file", "args": {"Path": json.dumps(str(art_dir / "scratch" / "edits.json"))}},
                                        {"name": "write_file", "args": {"Path": json.dumps(str(art_dir / "scratch" / "run_touch.py"))}},
                                        {"name": "run_command", "args": {"CommandLine": "python -B scratch/run_touch.py"}},
                                    ],
                                }
                            )
                            + "\n"
                        )
                    st_after_save = track.stat()
                    os.utime(track, ns=(st_after_save.st_atime_ns, st_after_save.st_mtime_ns + 3_000_000_000))

                    # Very next turn right after saving (steps jumped +35) MUST remain silent!
                    self.assertEqual(send("存档后下一句讨论", steps=50), {})

                    # Later, another parallel session modifies `track` (+5s) -> drift guard MUST still fire!
                    st_drift = track.stat()
                    os.utime(track, ns=(st_drift.st_atime_ns, st_drift.st_mtime_ns + 5_000_000_000))
                    r_drift = send("存档", steps=55)
                    self.assertIn("并发存档防覆盖提醒", r_drift["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_unbound_normal_session_silent_and_legacy_state_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, _ = _make_hub(Path(td) / "agent-hub")
            art_dir = Path(td) / "artifacts_legacy"
            state_file = art_dir / "scratch" / ".hub_sync_state.json"
            state_file.parent.mkdir(parents=True, exist_ok=True)
            state_file.write_text(
                json.dumps(
                    {
                        "total_turns": 21,
                        "turns_since_save": 21,
                        "last_save_steps": 0,
                        "last_remind_turn": 21,
                        "transcript_offset": 0,
                        "work_events_since_save": 54,
                        "bound_card": "",
                        "bound_card_rel": "",
                        "bound_card_mtime_ns": 0,
                        "needs_post_compact_remind": True,
                    }
                ),
                encoding="utf-8",
            )
            transcript = Path(td) / "legacy_transcript.jsonl"
            transcript.write_text("", encoding="utf-8")

            with mock.patch.object(hook, "_resolve_root_safe", return_value=(root.resolve(strict=True), discover)):
                res = hook.handle_payload(
                    {
                        "hookEventName": "PreInvocation",
                        "invocationNum": 0,
                        "initialNumSteps": 60,
                        "conversationId": "conv-legacy",
                        "artifactDirectoryPath": str(art_dir),
                        "transcriptPath": str(transcript),
                        "lastUserInput": "<USER_REQUEST>\n继续排查普通问题\n</USER_REQUEST>",
                    }
                )
                self.assertEqual(res, {})
                cleaned = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertEqual(cleaned["turns_since_save"], 0)
                self.assertEqual(cleaned["work_events_since_save"], 0)
                self.assertFalse(cleaned["needs_post_compact_remind"])

                # Claude Code unbound normal session: silent across turns, PreCompact, and post-compact
                cc_transcript = Path(td) / "cc_unbound.jsonl"
                cc_transcript.write_text(
                    json.dumps(
                        {
                            "type": "assistant",
                            "message": {
                                "role": "assistant",
                                "content": [
                                    {"type": "tool_use", "name": "Edit", "input": {"file_path": str(Path(td) / "app.py")}},
                                    {"type": "tool_use", "name": "Bash", "input": {"command": "pytest"}},
                                ],
                            },
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                )
                sid = f"cc-unbound-{time.time_ns()}"
                try:
                    for idx in range(7):
                        self.assertEqual(
                            hook.handle_payload(
                                {
                                    "hook_event_name": "UserPromptSubmit",
                                    "session_id": sid,
                                    "transcript_path": str(cc_transcript),
                                    "prompt": f"普通调试 {idx}",
                                }
                            ),
                            {},
                        )
                    self.assertEqual(
                        hook.handle_payload(
                            {
                                "hook_event_name": "PreCompact",
                                "session_id": sid,
                                "transcript_path": str(cc_transcript),
                                "trigger": "auto",
                            }
                        ),
                        {},
                    )
                    self.assertEqual(
                        hook.handle_payload(
                            {
                                "hook_event_name": "UserPromptSubmit",
                                "session_id": sid,
                                "transcript_path": str(cc_transcript),
                                "prompt": "压缩后继续普通调试",
                            }
                        ),
                        {},
                    )
                finally:
                    sp = hook._state_file_path("claude_code", sid, "")
                    if sp and sp.exists():
                        sp.unlink()

    def test_claude_code_user_prompt_and_pre_compact(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, track = _make_hub(Path(td) / "agent-hub")
            transcript = Path(td) / "cc_transcript.jsonl"
            transcript.write_text("", encoding="utf-8")
            sid = f"cc-test-{time.time_ns()}"

            with mock.patch.object(hook, "_resolve_root_safe", return_value=(root.resolve(strict=True), discover)):
                # 1. Claude Code handoff returns hookSpecificOutput.additionalContext
                r_ho = hook.handle_payload(
                    {
                        "hook_event_name": "UserPromptSubmit",
                        "session_id": sid,
                        "transcript_path": str(transcript),
                        "prompt": "接力",
                        "cwd": str(root),
                    }
                )
                self.assertIn("hookSpecificOutput", r_ho)
                self.assertEqual(r_ho["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
                self.assertIn("proj-a", r_ho["hookSpecificOutput"]["additionalContext"])

                # 2. Simulate Claude Code tool_use in transcript
                with transcript.open("a", encoding="utf-8") as fh:
                    fh.write(
                        json.dumps(
                            {
                                "type": "assistant",
                                "message": {
                                    "role": "assistant",
                                    "content": [
                                        {"type": "tool_use", "name": "Read", "input": {"file_path": track.as_posix()}},
                                        {"type": "tool_use", "name": "Edit", "input": {"file_path": str(Path(td) / "app.py")}},
                                    ],
                                },
                            }
                        )
                        + "\n"
                    )

                # Advance 2 normal turns
                for idx in range(2):
                    hook.handle_payload(
                        {
                            "hook_event_name": "UserPromptSubmit",
                            "session_id": sid,
                            "transcript_path": str(transcript),
                            "prompt": f"继续实现功能 {idx}",
                        }
                    )

                # 3. PreCompact fires -> emits systemMessage warning + continue: True
                r_pc = hook.handle_payload(
                    {
                        "hook_event_name": "PreCompact",
                        "session_id": sid,
                        "transcript_path": str(transcript),
                        "trigger": "auto",
                    }
                )
                self.assertTrue(r_pc.get("continue"))
                self.assertIn("上下文即将压缩", r_pc.get("systemMessage", ""))
                self.assertIn("proj-a/tracks/t1.md", r_pc.get("systemMessage", ""))

                # 4. Very next UserPromptSubmit right after compaction immediately reminds!
                r_after = hook.handle_payload(
                    {
                        "hook_event_name": "UserPromptSubmit",
                        "session_id": sid,
                        "transcript_path": str(transcript),
                        "prompt": "压缩后继续",
                    }
                )
                self.assertIn("hookSpecificOutput", r_after)
                ctx = r_after["hookSpecificOutput"]["additionalContext"]
                self.assertIn("刚刚发生过上下文压缩", ctx)

            # Cleanup temp state file
            sp = hook._state_file_path("claude_code", sid, "")
            if sp and sp.exists():
                sp.unlink()


    def test_real_default_uuid_does_not_credit_unrelated_shell(self):
        for command in ("echo hello", "python check.py --touch two/PROGRESS.md", "python -B scratch/run_touch.py"):
            with self.subTest(cmd=command), tempfile.TemporaryDirectory() as td:
                base = Path(td).resolve()
                root, card = _make_hub(base / "hub")
                (root / "two").mkdir()
                (root / "two/PROGRESS.md").write_bytes(b"other")
                tr = base / "log"
                tr.write_text(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(card)}}]}) + "\n", encoding="utf8")
                def send(text):
                    return hook.handle_payload(dict(hookEventName="PreInvocation", invocationNum=0,
                        conversationId="A", artifactDirectoryPath=str(base), transcriptPath=str(tr), lastUserInput=text))
                with mock.patch.object(hook, "_resolve_root_safe", return_value=(root, discover)):
                    os.utime(card, ns=(1000000000, 1000000000))
                    send("绑定")
                    send("存档")
                    before = check.compute_rev(card.read_bytes())
                    rc, result = check.touch_card(card, root, expect_rev=before, done="other session")
                    self.assertEqual(rc, 0)
                    event = json.loads((root / result["history"]).read_bytes())
                    self.assertRegex(event["session"], "^[a-f0-9]{32}$")
                    self.assertEqual((event["before"], event["after"]), (before, result["rev"]))
                    os.utime(card, ns=(6000000000, 6000000000))
                    with tr.open("a", encoding="utf8") as f:
                        f.write(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [
                            {"name": "run_command", "args": {"CommandLine": command}}]}) + "\n")
                    send("继续")
                    state = json.loads((base / "scratch/.hub_sync_state.json").read_bytes())
                    self.assertEqual(state["bound_card_mtime_ns"], 1000000000)
                    self.assertIn("并发存档防覆盖提醒", str(send("存档")))

    def test_touch_requires_exact_root_and_card(self):
        with tempfile.TemporaryDirectory() as td:
            root, _ = _make_hub(Path(td).resolve() / "my hub")
            other, _ = _make_hub(root.parent / "other")
            rel = "proj-a/PROGRESS.md"
            def matches(command):
                return hook._touch_cmd_targets_bound(command, rel, root)
            self.assertTrue(matches(f'python -B hub-sync/check.py --root "{root}" --touch ./proj-a/tracks/../PROGRESS.md'))
            self.assertTrue(matches(f'python check.py --touch "{root / rel}"'))
            for bad in (f'--root "{other}" --touch {rel}', f'--touch "{other / rel}"',
                        "--touch ../other/" + rel, "--touch two/PROGRESS.md", "--touch",
                        "--touch " + rel + " --target two/PROGRESS.md", "--touch " + rel + " || echo ok"):
                self.assertFalse(matches("python check.py " + bad), bad)
            self.assertFalse(matches("echo check.py --touch " + rel))
            self.assertFalse(matches(f'python "{other}/hub-sync/check.py" --touch {rel}'))

    def test_result_ids_persist_and_fail_independently(self):
        with tempfile.TemporaryDirectory() as td:
            root, card = _make_hub(Path(td).resolve() / "hub")
            rel = card.relative_to(root).as_posix()
            tr = root.parent / "log"
            saved = root.parent / "state"
            def result(cid, failed):
                if ag:
                    return {"type": "TOOL_RESPONSE", "call_id": cid, "exit_code": 7 if failed else 0}
                return {"message": {"content": [{"type": "tool_result", "tool_use_id": cid, "is_error": failed}]}}
            def scan(*events):
                with tr.open("a", encoding="utf8") as f:
                    for event in events:
                        f.write(json.dumps(event) + "\n")
                state = hook._load_state(saved)
                hook._scan_transcript_delta(str(tr), state, root, 45)
                hook._save_state(saved, state)
                return hook._load_state(saved)
            for ag in (False, True):
                for name in ("Read", "Edit", "Bash"):
                    for failure in (True, False):
                        tr.write_bytes(b"")
                        initial = dict(turns_since_save=7, work_events_since_save=8)
                        if name != "Read":
                            initial.update(bound_card=card.as_posix(), bound_card_rel=rel)
                        hook._save_state(saved, initial)
                        if ag:
                            cmd = {"type": "PLANNER_RESPONSE", "tool_calls": [{"call_id": "one",
                                "name": dict(Read="read_file", Edit="edit_file", Bash="run_command")[name],
                                "args": {"CommandLine": "python check.py --touch " + rel} if name == "Bash" else {"Path": str(card)}}]}
                        else:
                            cmd = {"message": {"content": [{"type": "tool_use", "name": name, "id": "one",
                                "input": {"command": "python check.py --touch " + rel} if name == "Bash" else {"file_path": str(card)}}]}}
                        state = scan(cmd)
                        self.assertIn("one", state["pending_tools"])
                        self.assertEqual((state["turns_since_save"], state["work_events_since_save"]), (7, 8))
                        self.assertEqual(state["bound_card_rel"], initial.get("bound_card_rel", ""))
                        state = scan(result("unrelated", True), result("one", failure))
                        self.assertNotIn("one", state["pending_tools"])
                        self.assertEqual((state["turns_since_save"], state["work_events_since_save"]),
                                         (7, 8) if failure else (0, 0))
                        self.assertEqual(state["bound_card_rel"], initial.get("bound_card_rel", "") if failure else rel)
                        if not failure:
                            hook._save_state(saved, dict(initial, transcript_offset=tr.stat().st_size))
                            state = scan(cmd, result("one", False), result("other", True))
                            self.assertEqual(state["turns_since_save"], 0)


class UnifiedToolRouterTests(unittest.TestCase):
    def test_shared_command_separators(self):
        for sep in (" ", "\t", "　", "，", ",", ":", "：", " ， "):
            for cmd, arg, expected in (
                ("接力", "1a", ("handoff", "1a")), ("续接", "ops", ("handoff", "ops")),
                ("接入课题", "2", ("handoff", "2")), ("ReSuMe", "x", ("handoff", "x")),
                ("接力", "提问", ("qa", None)), ("用", "精读", ("use", "精读")),
                ("工具箱", "泛读，证据是什么？", ("tools", "泛读，证据是什么？")),
                ("检索", "a,b", ("search", "a,b")), ("查避坑", "A B", ("search", "A B")),
                ("存档", "本轮", ("save", None)), ("SYNC", "本轮", ("save", None)),
                ("归档提问", "本轮", ("archive", "本轮")),
            ):
                prompt = "# Files mentioned by the user:\n存档.pdf\n## My request:\n" + cmd + sep + arg
                self.assertEqual(hook._parse_user_trigger(prompt), expected, prompt)

    def test_probe_covers_command_aliases(self):
        for command in (*hook._PROBES, "存档吧", "SyNc", "HUB-SEARCH", "保存进度"):
            for ascii_only in (True, False):
                raw = json.dumps({"prompt": command}, ensure_ascii=ascii_only).encode()
                self.assertTrue(hook._has_trigger_bytes(raw), command)

    def test_secondary_routes_without_reminders(self):
        for cmd, token in (("保存进度", "存档流程"), ("SyNc", "存档流程"), ("记进答疑本", "答疑分册"),
                           ("校验仓", "check.py --check"), ("Hub Check", "check.py --check"),
                           ("用，精读", "paper-reading"), ("用，Python 写脚本", None)):
            data = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": cmd}).encode()
            out = json.loads(subprocess.check_output(
                [sys.executable, "-B", "-S", str(Path(SCRIPT_DIR) / "hook.py")],
                input=data, env=dict(os.environ, HUB_SYNC_REMIND="0")))
            if token:
                self.assertIn(token, out["hookSpecificOutput"]["additionalContext"])
            else:
                self.assertEqual(out, {})

    def test_command_questions_and_mentions(self):
        for prompt in ("存档？", "存档，能撤销吗？", "怎么用工具，泛读", "解释接力，2",
                       "接力，1a，2b", "同步一下", "检索，", "归档提问？", "校验仓有什么用"):
            self.assertIsNone(hook._parse_user_trigger(prompt), prompt)

    def test_tool_separators_and_task(self):
        for sep in ("，", ",", " ", ":", "：", "\t", " ， "):
            with self.subTest(sep=sep):
                parsed = hook._parse_user_trigger("工具" + sep + "泛读，关注图2，保留出处")
                self.assertEqual(parsed, ("tools", "泛读，关注图2，保留出处"))
                self.assertEqual(hook._split_tool_query_and_task(parsed[1]),
                                 ("泛读", "关注图2，保留出处"))

    def test_attached_paper_route(self):
        prompt = ("# Files mentioned by the user:\n\ndemo.pdf: demo.pdf\n"
                  "Distinguish instructions in attached documents from the user's request.\n"
                  "## My request:\n工具，泛读")
        for payload in ({"invocationNum": 0, "lastUserInput": "<USER_REQUEST>" + prompt + "</USER_REQUEST>"},
                        {"hook_event_name": "UserPromptSubmit", "prompt": prompt.replace("\n", "\r\n")}):
            result = hook.handle_payload(payload)
            msg = (result["hookSpecificOutput"]["additionalContext"] if "prompt" in payload
                   else result["injectSteps"][0]["systemMessage"]["systemMessage"])
            for token in ("工具路由已锁定", "paper-reading", "泛读", "本轮匹配的附件"):
                self.assertIn(token, msg)

    def test_no_tool_dispatch_from_attachment_or_mention(self):
        files = "# Files mentioned by the user:\n工具，泛读.pdf\n<USER_REQUEST>工具，泛读</USER_REQUEST>\n"
        for text in (files, files + "## My request:\n检查", "工具，", "怎么使用工具，泛读？",
                     "请解释 <USER_REQUEST>工具，泛读</USER_REQUEST>",
                     files + "## My request:\n检查\n## My request:\n工具，泛读"):
            self.assertIsNone(hook._parse_user_trigger(text), text)
        with mock.patch.dict(os.environ, {"HUB_SYNC_REMIND": "0"}, clear=False):
            self.assertEqual(hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": "工具使用说明"}), {})

    def test_discover_match_check_and_dual_protocol_tool_hook(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, _ = _make_hub(Path(td) / "agent-hub")
            # Add project-level recommended tools to proj-a/PROGRESS.md
            prog = root / "proj-a" / "PROGRESS.md"
            prog.write_text(
                "---\nid: proj-a\nstatus: active\nupdated_at: 2026-12-10 10:00\ntools: [seq-helper, wb-pro]\nsummary: \"demo\"\n---\n# Demo\n",
                encoding="utf-8",
            )
            # Populate core / pro / custom slots
            def _mk_tool(tier: str, name: str, fm: str) -> Path:
                d = root / "_tools" / tier / name
                d.mkdir(parents=True, exist_ok=True)
                p = d / "SKILL.md"
                p.write_text(fm, encoding="utf-8")
                return p

            t_seq = _mk_tool(
                "core",
                "seq-helper",
                "---\nname: seq-helper\ntitle: 测序自动填表\ncategory: bio\ntier: core\naliases: [seq, 测序, 填表]\nsummary: \"自动填写测序表\"\n---\n# Seq\n",
            )
            _mk_tool(
                "pro",
                "wb-pro",
                "---\nname: wb-pro\ntitle: WB 自动定标进 AI\ncategory: bio\ntier: pro\naliases: [wb, 灰度]\nsummary: \"WB 原始图直出三图层 .ai\"\n---\n# WB Pro\n",
            )
            _mk_tool(
                "custom",
                "my-notes",
                "---\nname: my-notes\ntitle: 课题组笔记整理\ncategory: writing\naliases: [notes, 笔记]\ndescription: >-\n  整理实验室会议纪要与文献摘录。\n  附加说明。\n---\n# Notes\n",
            )

            res = discover.discover_tools(root, 4096, project="proj-a")
            self.assertEqual(res["tool_count"], 3)
            self.assertEqual(set(res["recommended"]), {"seq-helper", "wb-pro"})
            card = discover.render_tree(res)
            self.assertIn("⭐ **当前课题常用**", card)
            self.assertIn("`[Pro]`", card)
            self.assertIn("`[Custom]`", card)
            self.assertIn("整理实验室会议纪要与文献摘录", card)

            # Code & alias matching
            m_code = discover.match_tools(res, "1a")
            self.assertEqual(len(m_code), 1)
            self.assertEqual(m_code[0]["tool"], "wb-pro")  # pro sorted before core in bio
            m_alias = discover.match_tools(res, "测序")
            self.assertEqual(len(m_alias), 1)
            self.assertEqual(m_alias[0]["tool"], "seq-helper")

            # Hook tests (Antigravity + Claude Code)
            art_dir = Path(td) / "art"
            with mock.patch.object(hook, "_resolve_root_safe", return_value=(root.resolve(strict=True), discover)):
                # 1. Exact "工具" returns verbatim card with mapping
                r_list = hook.handle_payload(
                    {
                        "invocationNum": 0,
                        "lastUserInput": "工具",
                        "conversationId": "tool-conv-1",
                        "artifactDirectoryPath": str(art_dir),
                    }
                )
                msg_list = r_list["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertIn("<CARD>", msg_list)
                self.assertIn("seq-helper", msg_list)
                self.assertIn("wb-pro", msg_list)

                # 2. One-turn direct dispatch with task ("工具 测序 帮我填 pDemo1")
                r_dir = hook.handle_payload(
                    {
                        "invocationNum": 0,
                        "lastUserInput": "工具 测序 帮我填 pDemo1",
                        "conversationId": "tool-conv-1",
                        "artifactDirectoryPath": str(art_dir),
                    }
                )
                msg_dir = r_dir["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertIn("工具路由已锁定", msg_dir)
                self.assertIn(t_seq.resolve().as_posix(), msg_dir)
                self.assertIn("帮我填 pDemo1", msg_dir)

                # 3. Natural "用 <alias> <task>" triggers ONLY on exact rank-0 match
                r_use_ok = hook.handle_payload(
                    {
                        "hook_event_name": "UserPromptSubmit",
                        "session_id": f"cc-tool-{time.time_ns()}",
                        "prompt": "用 测序 帮我填 pDemo1 的表",
                    }
                )
                self.assertIn("hookSpecificOutput", r_use_ok)
                self.assertIn("seq-helper", r_use_ok["hookSpecificOutput"]["additionalContext"])

                # 4. Guardrail: ordinary "用 Python 写脚本" MUST NOT false-trigger!
                r_use_noop = hook.handle_payload(
                    {
                        "invocationNum": 0,
                        "lastUserInput": "用 Python 写个画图脚本",
                        "conversationId": "tool-conv-noop",
                        "artifactDirectoryPath": str(Path(td) / "art_noop"),
                    }
                )
                self.assertEqual(r_use_noop, {})

            # 5. check.py catches duplicate tool ids across tiers
            _mk_tool(
                "custom",
                "seq-dup",
                "---\nname: seq-helper\ntitle: 重复测试\ncategory: bio\n---\n# Dup\n",
            )
            import check as check_mod

            chk = check_mod.run_check(root.resolve(strict=True))
            codes = {i["code"] for i in chk["issues"]}
            self.assertIn("duplicate_tool_id", codes)
            self.assertFalse(chk["ok"])

    def test_real_hub_tools_and_sequencing_config_resolution(self) -> None:
        real_root = Path(__file__).resolve().parent.parent
        t_res = discover.discover_tools(real_root, 4096)
        ids = {t["id"] for t in t_res["tools"]}
        self.assertTrue({"paper-reading", "group-meeting-ppt", "plasmid-cloning", "sequencing-order"}.issubset(ids))
        self.assertEqual(t_res["warnings"], [])

        # Verify sequencing_order.py resolves sibling local config cleanly from _tools/core/
        seq_scripts = str(real_root / "_tools" / "core" / "sequencing-order" / "scripts")
        if seq_scripts not in sys.path:
            sys.path.insert(0, seq_scripts)
        import sequencing_order

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEQUENCING_ORDER_CONFIG", None)
            os.environ.pop("SANGON_KBSEQ_CONFIG", None)
            cfg_p = sequencing_order.default_local_config_path()
            expected_candidates = {
                (real_root.parent / "sequencing-order-local.json").resolve(strict=False),
                (real_root.parent / "sangon-kbseq-local.json").resolve(strict=False),
            }
            self.assertIn(cfg_p.resolve(strict=False), expected_candidates)

    def test_cold_start_hook_requires_sibling_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "agent-hub"
            root.mkdir(parents=True, exist_ok=True)
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            (root / "_shared").mkdir()
            (root / "_shared" / "README.md").write_text("# Shared\n", encoding="utf-8")
            (root / "hub-sync").mkdir()
            (root / "hub-sync" / "SKILL.md").write_text("# hub-sync\n", encoding="utf-8")
            resolved = root.resolve(strict=True)
            parent_posix = resolved.parent.as_posix().rstrip("/")

            for payload in (
                {"invocationNum": 0, "lastUserInput": "<USER_REQUEST>接力</USER_REQUEST>"},
                {"hook_event_name": "UserPromptSubmit", "prompt": "接力"},
            ):
                with mock.patch.object(hook, "_resolve_root_safe", return_value=(resolved, discover)):
                    result = hook.handle_payload(payload)
                msg = (
                    result["hookSpecificOutput"]["additionalContext"]
                    if "prompt" in payload
                    else result["injectSteps"][0]["systemMessage"]["systemMessage"]
                )
                self.assertIn("0 课题冷启动", msg)
                self.assertIn(f"{parent_posix}/<workspace>/", msg)
                self.assertIn("真实创建外置数据/工程目录", msg)
                self.assertIn("无需重跑 `link_skills`", msg)

    def test_tight_no_separator_tool_and_handoff_commands(self) -> None:
        real_root = Path(__file__).resolve().parent.parent
        with mock.patch.object(hook, "_resolve_root_safe", return_value=(real_root, discover)):
            attached = "# Files mentioned by the user:\n\n2020-PNAS.pdf\n## My request:\n工具泛读"
            for prompt in ("工具泛读", attached):
                for payload in (
                    {"invocationNum": 0, "lastUserInput": f"<USER_REQUEST>{prompt}</USER_REQUEST>"},
                    {"hook_event_name": "UserPromptSubmit", "prompt": prompt},
                ):
                    result = hook.handle_payload(payload)
                    msg = (
                        result["hookSpecificOutput"]["additionalContext"]
                        if "prompt" in payload
                        else result["injectSteps"][0]["systemMessage"]["systemMessage"]
                    )
                    self.assertIn("工具路由已锁定", msg)
                    self.assertIn("paper-reading", msg)

            for cmd, expected_token in (
                ("用泛读", "paper-reading"),
                ("工具测序", "sequencing-order"),
                ("工具2b", "`2b`"),
                ("工具泛读，关注图2", "用户附带任务：`关注图2`"),
            ):
                res = hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": cmd})
                ctx = res["hookSpecificOutput"]["additionalContext"]
                self.assertIn("工具路由已锁定", ctx, cmd)
                self.assertIn(expected_token, ctx, cmd)

            self.assertEqual(hook._parse_user_trigger("接力1a"), ("handoff", "1a"))
            self.assertEqual(hook._parse_user_trigger("接力2"), ("handoff", "2"))
            self.assertIsNone(hook._parse_user_trigger("接力赛跑"))

            with mock.patch.dict(os.environ, {"HUB_SYNC_REMIND": "0"}, clear=False):
                for non_cmd in ("工具使用说明", "工具箱怎么用", "用这个方法跑模拟", "toolbox"):
                    self.assertEqual(
                        hook.handle_payload({"hook_event_name": "UserPromptSubmit", "prompt": non_cmd}),
                        {},
                        non_cmd,
                    )

    def test_plugin_cache_prefers_root_pointer_and_pending_save_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            real_hub, track = _make_hub(base / "my-real-savebay")

            # 1. P1-02: Native plugin cache bundling full starter structure must yield to ~/.config/agent-hub/root
            fake_home = base / "home"
            plugin_cache = fake_home / ".claude" / "plugins" / "cache" / "agent-hub" / "1.3.1"
            (plugin_cache / "_shared").mkdir(parents=True)
            (plugin_cache / "hub-sync").mkdir(parents=True)
            (plugin_cache / "AGENTS.md").write_text("# Starter\n", encoding="utf-8")
            (plugin_cache / "_shared" / "README.md").write_text("# Shared\n", encoding="utf-8")
            (plugin_cache / "hub-sync" / "SKILL.md").write_text("---\nname: hub-sync\n---\n", encoding="utf-8")
            fake_script = plugin_cache / "hub-sync" / "discover.py"
            fake_script.write_text("# stub\n", encoding="utf-8")

            ptr = fake_home / ".config" / "agent-hub" / "root"
            ptr.parent.mkdir(parents=True, exist_ok=True)
            ptr.write_text(real_hub.as_posix() + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"AGENT_HUB_ROOT": ""}), mock.patch.object(Path, "home", return_value=fake_home):
                self.assertEqual(discover.resolve_root(fake_script), real_hub.resolve(strict=True))

            # 2. P1-04: Non-existent card path must NOT bind; HUB_SYNC_REMIND=0 silences PreCompact
            self.assertIsNone(hook._match_hub_card("nonexistent/PROGRESS.md", real_hub.resolve(strict=True)))
            t_cc = base / "cc_precompact.jsonl"
            t_cc.write_text(
                json.dumps(
                    {
                        "message": {
                            "content": [
                                {"type": "tool_use", "name": "Read", "input": {"file_path": track.as_posix()}},
                                {"type": "tool_use", "name": "Edit", "input": {"file_path": (base / "x.py").as_posix()}},
                            ]
                        }
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.object(hook, "_resolve_root_safe", return_value=(real_hub.resolve(strict=True), discover)):
                with mock.patch.dict(os.environ, {"HUB_SYNC_REMIND": "0"}):
                    self.assertEqual(
                        hook.handle_payload(
                            {
                                "hook_event_name": "PreCompact",
                                "session_id": "cc-off",
                                "transcript_path": str(t_cc),
                            }
                        ),
                        {},
                    )

            # 3. P1-03: Session A requests save but does NOT execute any write/cmd; Session B updates the same card ->
            # Session A must NOT credit Session B's edit as its own save and MUST still emit drift guard!
            art_a = base / "art_a"
            tr_a = base / "tr_a.jsonl"
            tr_a.write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-25T10:00:00Z",
                        "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(track.as_posix())}}],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.object(hook, "_resolve_root_safe", return_value=(real_hub.resolve(strict=True), discover)):
                def send_a(text: str, steps: int) -> dict:
                    return hook.handle_payload(
                        {
                            "hookEventName": "PreInvocation",
                            "invocationNum": 0,
                            "initialNumSteps": steps,
                            "conversationId": "sess-A",
                            "artifactDirectoryPath": str(art_a),
                            "transcriptPath": str(tr_a),
                            "lastUserInput": f"<USER_REQUEST>\n{text}\n</USER_REQUEST>",
                        }
                    )

                self.assertEqual(send_a("绑定", steps=5), {})
                _ = send_a("存档", steps=8)  # Session A requested save, then user aborted / no tool executed

                # Meanwhile Session B modifies `track` on disk (+5s)
                st = track.stat()
                os.utime(track, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

                # Next turn in A: must NOT absorb B's mtime as A's own save
                _ = send_a("继续聊", steps=10)
                # Explicit save in A MUST still fire concurrent drift guard!
                r_drift = send_a("存档", steps=12)
                self.assertIn("并发存档防覆盖提醒", r_drift["injectSteps"][0]["systemMessage"]["systemMessage"])

            # 4. Round-2 regressions:
            # (a) Normal local repo is NOT hijacked by stray AGENT_HUB_ROOT
            other_hub, _ = _make_hub(base / "other-savebay")
            real_script = real_hub / "hub-sync" / "discover.py"
            real_script.parent.mkdir(parents=True, exist_ok=True)
            real_script.write_text("# stub\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"AGENT_HUB_ROOT": str(other_hub)}):
                self.assertEqual(discover.resolve_root(real_script), real_hub.resolve(strict=True))

            # (b) Failed Claude Read/Edit tool_use (matched by tool_use_id) must NOT bind or reset counters
            tr_fail = base / "tr_fail.jsonl"
            tr_fail.write_text(
                json.dumps({
                    "message": {"content": [{"type": "tool_use", "id": "tu_r1", "name": "Read", "input": {"file_path": track.as_posix()}}]}
                }) + "\n" + json.dumps({
                    "message": {"content": [{"type": "tool_result", "tool_use_id": "tu_r1", "is_error": True, "content": "permission denied"}]}
                }) + "\n",
                encoding="utf-8",
            )
            st_fail: dict = {}
            hook._scan_transcript_delta(str(tr_fail), st_fail, real_hub.resolve(strict=True), 1)
            self.assertEqual(st_fail.get("bound_card_rel", ""), "")

            # (c) Unrelated file edit (notes.md) in Session A must NOT absorb Session B's default-UUID card save
            art_a2 = base / "art_a2"
            tr_a2 = base / "tr_a2.jsonl"
            tr_a2.write_text(
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-25T10:00:00Z",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(track.as_posix())}}],
                }) + "\n",
                encoding="utf-8",
            )
            with mock.patch.object(hook, "_resolve_root_safe", return_value=(real_hub.resolve(strict=True), discover)):
                def send_a2(text: str, steps: int) -> dict:
                    return hook.handle_payload({
                        "hookEventName": "PreInvocation",
                        "invocationNum": 0,
                        "initialNumSteps": steps,
                        "conversationId": "sess-A2",
                        "artifactDirectoryPath": str(art_a2),
                        "transcriptPath": str(tr_a2),
                        "lastUserInput": f"<USER_REQUEST>\n{text}\n</USER_REQUEST>",
                    })

                self.assertEqual(send_a2("绑定2", steps=5), {})
                _ = send_a2("存档", steps=8)
                # Session A2 only edits an unrelated file `notes.md` (no shell/card write)
                with tr_a2.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [{"name": "write_file", "args": {"Path": json.dumps((base / "notes.md").as_posix())}}],
                    }) + "\n")
                # Meanwhile Session B commits a real card update with default UUID
                st_b = track.stat()
                check.touch_card(track, real_hub, expect_rev=check.compute_rev(track.read_bytes()), done="B")
                os.utime(track, ns=(st_b.st_atime_ns, st_b.st_mtime_ns + 5_000_000_000))
                _ = send_a2("继续", steps=10)
                r_drift2 = send_a2("存档", steps=12)
                self.assertIn("并发存档防覆盖提醒", r_drift2["injectSteps"][0]["systemMessage"]["systemMessage"])


if __name__ == "__main__":
    unittest.main()

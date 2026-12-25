"""Upgrade transaction tests use synthetic releases and never touch client settings."""
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import upgrade

_REAL_SMOKE = upgrade.smoke


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "installed"
        self.src = self.root.parent / "upstream"
        self.root.mkdir()
        self.protected = {"_shared/README.md", "_tools/pro/a", "_tools/custom/b",
                          "demo/PROGRESS.md", "check_env.sh", "demo/scripts/data.txt"}
        for name in self.protected | {"AGENTS.md"}:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"keep")
        files = {}
        for name in self.protected | upgrade.REQUIRED | {"_tools/core/demo/a.sh"}:
            path = self.src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"new")
            files[name] = upgrade.digest(path)
        (self.src / upgrade.MANIFEST).write_text(json.dumps({"version": "test", "files": files}))
        mock = patch.object(upgrade, "smoke")
        self.smoke = mock.start()
        self.addCleanup(mock.stop)
        quiet = patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)

    def assert_restored(self):
        self.assertEqual((self.root / "AGENTS.md").read_bytes(), b"keep")
        self.assertFalse((self.root / "_tools/core/demo/a.sh").exists())
        self.assertFalse((self.root / upgrade.MANIFEST).exists())

    def test_dry_run_and_bad_hash(self):
        upgrade.update(self.root, self.src, dry=True)
        self.assertFalse((self.root / ".hub-backups").exists())
        (self.src / "AGENTS.md").write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            upgrade.update(self.root, self.src)
        self.assert_restored()

    def test_smoke_failure_rolls_back(self):
        self.smoke.side_effect = [None, RuntimeError("post-install failure")]
        with self.assertRaisesRegex(RuntimeError, "post-install"):
            upgrade.update(self.root, self.src)
        self.assert_restored()

    def test_mid_copy_failure(self):
        original = upgrade.install

        def fail_once(path, data, mode):
            if path.name == "check.py":
                raise OSError("copy stopped")
            original(path, data, mode)

        with patch.object(upgrade, "install", fail_once), self.assertRaises(OSError):
            upgrade.update(self.root, self.src)
        self.assert_restored()

    def test_protection_and_manual_rollback(self):
        upgrade.update(self.root, self.src)
        for name in self.protected:
            self.assertEqual((self.root / name).read_bytes(), b"keep")
        self.assertEqual((self.root / "AGENTS.md").read_bytes(), b"new")
        upgrade.update(self.root, rollback=True)
        self.assert_restored()

    def test_rollback_preserves_later_edits(self):
        upgrade.update(self.root, self.src)
        (self.root / "AGENTS.md").write_bytes(b"edited")
        with self.assertRaisesRegex(RuntimeError, "Local edit"):
            upgrade.update(self.root, rollback=True)
        self.assertEqual((self.root / "AGENTS.md").read_bytes(), b"edited")

    def test_interrupted_transaction_recovery(self):
        upgrade.update(self.root, self.src)
        journal = next((self.root / ".hub-backups").glob("*/transaction.json"))
        data = json.loads(journal.read_bytes())
        upgrade.journal(journal.parent, data, "applying")
        self.assertEqual(upgrade.update(self.root, self.src), "recovered")
        self.assert_restored()

    def test_non_hub_sync_update_uses_quick_sanity_instead_of_full_smoke(self):
        # First update installs hub-sync/ files -> calls smoke twice
        upgrade.update(self.root, self.src)
        self.assertEqual(self.smoke.call_count, 2)
        self.smoke.reset_mock()

        # Second update changes ONLY AGENTS.md (outside hub-sync/) -> calls quick_sanity, NOT smoke
        (self.src / "AGENTS.md").write_bytes(b"docs-only-v2")
        manifest = json.loads((self.src / upgrade.MANIFEST).read_text(encoding="utf-8"))
        manifest["version"] = "test-2"
        manifest["files"]["AGENTS.md"] = upgrade.digest(self.src / "AGENTS.md")
        (self.src / upgrade.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")

        with patch.object(upgrade, "quick_sanity") as qs:
            upgrade.update(self.root, self.src)
        self.smoke.assert_not_called()
        self.assertEqual(qs.call_count, 2)
        self.assertEqual((self.root / "AGENTS.md").read_bytes(), b"docs-only-v2")

    def test_smoke_runs_fast_core_targets_without_heavy_wrappers(self):
        with tempfile.TemporaryDirectory() as td:
            fake_root = Path(td)
            sync_dir = fake_root / "hub-sync"
            sync_dir.mkdir()
            for fname, _ in upgrade.CORE_SMOKE_TARGETS:
                (sync_dir / fname).write_text("# stub\n", encoding="utf-8")
            with patch("upgrade.subprocess.run") as run_mock:
                _REAL_SMOKE(fake_root)
            cmd = run_mock.call_args[0][0]
            self.assertIn("test_discover", cmd)
            self.assertIn("test_upgrade.UpgradeTests", cmd)
            self.assertNotIn("discover", cmd)


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class WrapperTests(unittest.TestCase):
    REPO_ROOT = Path(__file__).resolve().parents[1]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.hub = self._make_sandbox_hub(self.base / "hub")
        self.zip_path = self.base / "release.zip"
        self._make_release_zip(self.zip_path)
        self.server, self.port, self.requests_log = self._start_server(self.zip_path.read_bytes())
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()

    def _make_release_zip(self, zip_path: Path, prefix: str = "savebay-main/", add_macosx: bool = True):
        manifest = json.dumps({"version": "1.3.0", "files": {"AGENTS.md": "dummy"}}, indent=2)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(prefix + "AGENTS.md", "# Synthetic Agents\n")
            zf.writestr(prefix + "hub-release.json", manifest)
            if add_macosx:
                zf.writestr("__MACOSX/._AGENTS.md", "appledouble")

    def _make_sandbox_hub(self, hub_dir: Path) -> Path:
        hub_dir.mkdir(parents=True, exist_ok=True)
        for name in ("update_hub.ps1", "update_hub.sh"):
            shutil.copyfile(self.REPO_ROOT / name, hub_dir / name)
        (hub_dir / "AGENTS.md").write_text("# Hub\n", encoding="utf8")
        sync_dir = hub_dir / "hub-sync"
        sync_dir.mkdir()
        stub = (
            "import argparse, json\n"
            "from pathlib import Path\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('--root', type=Path, required=True)\n"
            "p.add_argument('--source', type=Path)\n"
            "p.add_argument('--rollback', action='store_true')\n"
            "p.add_argument('--dry-run', action='store_true')\n"
            "a = p.parse_args()\n"
            "info = {\n"
            "  'source': str(a.source) if a.source else None,\n"
            "  'has_agents': bool(a.source and (a.source / 'AGENTS.md').is_file()),\n"
            "  'has_manifest': bool(a.source and (a.source / 'hub-release.json').is_file()),\n"
            "}\n"
            "(a.root / 'receipt.json').write_text(json.dumps(info), encoding='utf8')\n"
        )
        (sync_dir / "upgrade.py").write_text(stub, encoding="utf8")
        return hub_dir

    def _start_server(self, zip_bytes: bytes):
        requests_log = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests_log.append(self.path)
                if self.path.endswith("/old-repo/archive/refs/heads/main.zip"):
                    self.send_response(301)
                    self.send_header("Location", "/mid-repo/archive/refs/heads/main.zip")
                    self.end_headers()
                elif self.path.endswith("/mid-repo/archive/refs/heads/main.zip"):
                    self.send_response(301)
                    self.send_header("Location", "/repo/archive/refs/heads/main.zip")
                    self.end_headers()
                elif self.path.endswith("/repo/archive/refs/heads/main.zip"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(len(zip_bytes)))
                    self.end_headers()
                    self.wfile.write(zip_bytes)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = _ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, port, requests_log

    def _clean_env(self, extra_bins=None) -> dict:
        env = {}
        drop = {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}
        for k, v in os.environ.items():
            if k.lower() not in drop:
                env[k] = v
        parts = [str(p) for p in (extra_bins or [])]
        parts.append(str(Path(sys.executable).parent))
        if "PATH" in env and env["PATH"]:
            parts.append(env["PATH"])
        env["PATH"] = os.pathsep.join(parts)
        home = self.base / "home"
        home.mkdir(exist_ok=True)
        env.update(HOME=str(home), USERPROFILE=str(home))
        env.pop("AGENT_HUB_ROOT", None)
        return env

    def _read_receipt(self) -> dict:
        receipt = self.hub / "receipt.json"
        self.assertTrue(receipt.is_file(), "upgrade stub did not produce receipt.json")
        return json.loads(receipt.read_text(encoding="utf8"))

    def _find_bash(self):
        if os.name != "nt":
            return shutil.which("bash")
        for candidate in (Path(r"C:\Program Files\Git\usr\bin\bash.exe"), Path(r"C:\Program Files\Git\bin\bash.exe")):
            if candidate.is_file():
                return str(candidate)
        return None

    def _run_ps1(self, args, env=None):
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(self.hub / "update_hub.ps1"), *args]
        return subprocess.run(cmd, cwd=self.hub, env=env or self._clean_env(),
                              capture_output=True, encoding="utf-8", errors="replace", timeout=30)

    def _run_sh(self, args, env=None):
        bash = self._find_bash()
        extra = []
        if os.name == "nt":
            for candidate in (Path(r"C:\Program Files\Git\mingw64\bin"), Path(r"C:\Program Files\Git\usr\bin")):
                if candidate.is_dir():
                    extra.append(candidate)
        run_env = env if env is not None else self._clean_env()
        if extra:
            run_env = dict(run_env)
            run_env["PATH"] = run_env["PATH"] + os.pathsep + os.pathsep.join(str(p) for p in extra)
        cmd = [bash, str(self.hub / "update_hub.sh"), *args]
        return subprocess.run(cmd, cwd=self.hub, env=run_env,
                              capture_output=True, encoding="utf-8", errors="replace", timeout=30)

    @unittest.skipUnless(os.name == "nt", "PowerShell wrapper tests run on Windows")
    def test_ps1_local_zip_source(self):
        res = self._run_ps1(["-NoLink", "-LocalSource", str(self.zip_path)])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        receipt = self._read_receipt()
        self.assertTrue(receipt["has_agents"])
        self.assertTrue(receipt["has_manifest"])

    @unittest.skipUnless(os.name == "nt", "PowerShell wrapper tests run on Windows")
    def test_ps1_git_failure_falls_back_to_zip(self):
        bin_dir = self.base / "bin_fail"
        bin_dir.mkdir()
        (bin_dir / "git.cmd").write_text("@echo off\r\nexit /b 128\r\n", encoding="ascii")
        res = self._run_ps1(
            ["-NoLink", "-RepoUrl", f"http://127.0.0.1:{self.port}/repo"],
            env=self._clean_env([bin_dir]),
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        receipt = self._read_receipt()
        self.assertTrue(receipt["has_agents"])
        self.assertTrue(receipt["has_manifest"])

    @unittest.skipUnless(os.name == "nt", "PowerShell wrapper tests run on Windows")
    def test_ps1_proxy_forwarded_to_git_and_zip(self):
        bin_dir = self.base / "bin_proxy"
        bin_dir.mkdir()
        log_file = self.base / "git_args.txt"
        (bin_dir / "git.cmd").write_text(
            "@echo off\r\n"
            "echo %*>> \"%FAKE_GIT_LOG%\"\r\n"
            "exit /b 128\r\n",
            encoding="ascii",
        )
        env = self._clean_env([bin_dir])
        env["FAKE_GIT_LOG"] = str(log_file)
        proxy_url = f"http://127.0.0.1:{self.port}"
        res = self._run_ps1(
            ["-NoLink", "-RepoUrl", "http://example.invalid/repo", "-Proxy", proxy_url],
            env=env,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        git_args = log_file.read_text(encoding="utf8")
        self.assertIn(f"http.proxy={proxy_url}", git_args)
        self.assertIn(f"https.proxy={proxy_url}", git_args)
        self.assertIn("http://example.invalid/repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertTrue(self._read_receipt()["has_manifest"])

    @unittest.skipUnless(os.name == "nt", "PowerShell wrapper tests run on Windows")
    def test_ps1_git_timeout_falls_back_to_zip(self):
        bin_dir = self.base / "bin_slow"
        bin_dir.mkdir()
        (bin_dir / "git.cmd").write_text(
            "@echo off\r\n"
            "\"%FAKE_PYTHON%\" -c \"import time; time.sleep(15)\"\r\n",
            encoding="ascii",
        )
        env = self._clean_env([bin_dir])
        env["FAKE_PYTHON"] = sys.executable
        t0 = time.monotonic()
        res = self._run_ps1(
            ["-NoLink", "-RepoUrl", f"http://127.0.0.1:{self.port}/repo", "-TimeoutSec", "2"],
            env=env,
        )
        elapsed = time.monotonic() - t0
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertLess(elapsed, 12.0)
        self.assertTrue(self._read_receipt()["has_manifest"])

    def test_interrupted_upgrade_skips_restored_linker(self):
        for name in ("upgrade.py", "discover.py", "check.py"):
            shutil.copyfile(self.REPO_ROOT / "hub-sync" / name, self.hub / "hub-sync" / name)
        for ext in ("ps1", "sh"):
            if ext == "ps1" and os.name != "nt" or ext == "sh" and not self._find_bash():
                continue
            linker = self.hub / ("link_skills." + ext)
            old = b"Set-Content invoked old\n" if ext == "ps1" else b"#!/usr/bin/env bash\ntouch invoked\n"
            backup = self.hub / ".hub-backups" / ext
            (backup / "files").mkdir(parents=True)
            original = backup / "files" / linker.name
            original.write_bytes(old)
            for phase in ("applying", "restoring"):
                linker.write_bytes(b"new")
                info = dict(changes=[dict(name=linker.name, old=upgrade.digest(original),
                                          new=upgrade.digest(linker), mode=0o755)])
                upgrade.journal(backup, info, phase)
                res = (self._run_ps1(["-LocalSource", str(self.zip_path)]) if ext == "ps1" else
                       self._run_sh(["--local-source", self.zip_path.as_posix()]))
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn("Interrupted transaction recovered", res.stdout)
                self.assertEqual(linker.read_bytes(), old)
                self.assertFalse((self.hub / "invoked").exists())
                self.assertEqual(json.loads((backup / "transaction.json").read_bytes())["state"], "rolled_back")

    def test_sh_local_zip_source(self):
        if not self._find_bash():
            self.skipTest("bash not available")
        zip_arg = self.zip_path.as_posix()
        res = self._run_sh(["--no-link", "--local-source", zip_arg])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        receipt = self._read_receipt()
        self.assertTrue(receipt["has_agents"])
        self.assertTrue(receipt["has_manifest"])

    def test_sh_git_failure_and_proxy_fallback(self):
        if not self._find_bash():
            self.skipTest("bash not available")
        bin_dir = self.base / "sh_bin"
        bin_dir.mkdir()
        log_file = self.base / "sh_git_args.txt"
        fake_git = bin_dir / "git"
        fake_git.write_bytes(
            b"#!/bin/sh\n"
            b"printf '%s\\n' \"$@\" >> \"$FAKE_GIT_LOG\"\n"
            b"exit 128\n"
        )
        fake_git.chmod(0o755)
        env = self._clean_env([bin_dir])
        env["FAKE_GIT_LOG"] = log_file.as_posix()
        proxy_url = f"http://127.0.0.1:{self.port}"
        res = self._run_sh(
            ["--no-link", "--repo", "http://example.invalid/repo", "--proxy", proxy_url],
            env=env,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        git_args = log_file.read_text(encoding="utf8")
        self.assertIn(f"http.proxy={proxy_url}", git_args)
        self.assertIn(f"https.proxy={proxy_url}", git_args)
        self.assertIn("http://example.invalid/repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertTrue(self._read_receipt()["has_manifest"])

    @unittest.skipUnless(os.name == "nt", "PowerShell wrapper tests run on Windows")
    def test_ps1_follows_301_renamed_repo_redirect(self):
        bin_dir = self.base / "bin_301"
        bin_dir.mkdir()
        (bin_dir / "git.cmd").write_text("@echo off\r\nexit /b 128\r\n", encoding="ascii")
        res = self._run_ps1(
            ["-NoLink", "-RepoUrl", f"http://127.0.0.1:{self.port}/old-repo"],
            env=self._clean_env([bin_dir]),
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("/old-repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertIn("/mid-repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertIn("/repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertTrue(self._read_receipt()["has_manifest"])

    def test_sh_follows_301_renamed_repo_redirect(self):
        if not self._find_bash():
            self.skipTest("bash not available")
        bin_dir = self.base / "sh_bin_301"
        bin_dir.mkdir()
        fake_git = bin_dir / "git"
        fake_git.write_bytes(b"#!/bin/sh\nexit 128\n")
        fake_git.chmod(0o755)
        res = self._run_sh(
            ["--no-link", "--repo", f"http://127.0.0.1:{self.port}/old-repo"],
            env=self._clean_env([bin_dir]),
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("/old-repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertIn("/mid-repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertIn("/repo/archive/refs/heads/main.zip", self.requests_log)
        self.assertTrue(self._read_receipt()["has_manifest"])


COMPOUND = ["python /a/hub-sync/hook.py" + suffix for suffix in (
    " && echo custom", " || echo custom", ";echo custom", "|cat", ">file", "<file",
    " \x60echo custom\x60", " $(echo custom)", " --unrelated", " --flag x", " & echo custom",
)] + ["python --unrelated /a/hub-sync/hook.py", "python -c /a/hub-sync/hook.py"]


class LinkSkillsSafetyTests(unittest.TestCase):
    REPO_ROOT = Path(__file__).resolve().parents[1]

    def _make_fake_hub(self, hub_dir: Path) -> Path:
        hub_dir.mkdir(parents=True, exist_ok=True)
        (hub_dir / "AGENTS.md").write_text("# SaveBay\n", encoding="utf-8")
        (hub_dir / "hub-sync").mkdir()
        (hub_dir / "hub-sync" / "SKILL.md").write_text("---\nname: hub-sync\n---\n", encoding="utf-8")
        (hub_dir / "hub-sync" / "hook.py").write_text("# stub\n", encoding="utf-8")
        (hub_dir / "extra-skill").mkdir()
        (hub_dir / "extra-skill" / "SKILL.md").write_text("---\nname: extra-skill\n---\n", encoding="utf-8")
        for name in ("link_skills.ps1", "link_skills.sh"):
            src = self.REPO_ROOT / name
            if src.is_file():
                shutil.copyfile(src, hub_dir / name)
        return hub_dir

    @unittest.skipUnless(os.name == "nt", "PowerShell link safety tests run on Windows")
    def test_ps1_preserves_mixed_claude_hooks_codex_custom_and_external_links(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            fake_home = base / "home"
            (fake_home / ".claude").mkdir(parents=True)
            (fake_home / ".codex").mkdir(parents=True)
            hub = self._make_fake_hub(base / "work" / "savebay")

            cc_settings = fake_home / ".claude" / "settings.json"
            cc_settings.write_text(
                json.dumps(
                    {
                        "customFlag": 42,
                        "hooks": {
                            "UserPromptSubmit": [
                                {
                                    "matcher": "",
                                    "hooks": [
                                        {"type": "command", "command": "python old/hub-sync/hook.py", "timeout": 5},
                                        *[{"type": "command", "command": cmd} for cmd in COMPOUND],
                                        {"type": "command", "command": "python my_personal_hook.py", "timeout": 10},
                                        {"type": "command", "command": "python my-hub-sync/hook.py.bak", "timeout": 10},
                                        {"type": "command", "command": "python audit.py --watch hub-sync/hook.py", "timeout": 10},
                                    ],
                                }
                            ]
                        },
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            codex_md = fake_home / ".codex" / "AGENTS.md"
            original_codex = "# Agent Hub 接力（各工作区通用）\n\n仅在用户发出 Agent Hub 口令时适用。\n\n- 存档前必须向我确认\n"
            codex_md.write_text(original_codex, encoding="utf-8")

            env = dict(os.environ)
            env["USERPROFILE"] = str(fake_home)
            env["HOME"] = str(fake_home)
            res = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(hub / "link_skills.ps1"), "-IncludeAll"],
                cwd=hub, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

            orig = cc_settings.with_name("settings.json.savebay.orig.bak")
            first_bytes = orig.read_bytes()
            updated_cc = json.loads(cc_settings.read_text(encoding="utf-8"))
            self.assertEqual(updated_cc["customFlag"], 42)
            all_cmds = [h["command"] for grp in updated_cc["hooks"]["UserPromptSubmit"] for h in grp["hooks"]]
            self.assertNotIn("python old/hub-sync/hook.py", all_cmds)
            self.assertTrue(set(COMPOUND).issubset(all_cmds), all_cmds)
            self.assertIn("python my_personal_hook.py", all_cmds)
            self.assertIn("python my-hub-sync/hook.py.bak", all_cmds)
            self.assertIn("python audit.py --watch hub-sync/hook.py", all_cmds)
            self.assertTrue(any(c.endswith("hub-sync/hook.py") for c in all_cmds))
            self.assertTrue((fake_home / ".claude" / "settings.json.savebay.orig.bak").is_file())
            self.assertTrue((fake_home / ".claude" / "settings.json.savebay.bak").is_file())

            self.assertEqual(codex_md.read_text(encoding="utf-8"), original_codex)

            self.assertEqual((fake_home / ".config" / "agent-hub" / "mode").read_text(encoding="utf-8").strip(), "all")
            updated_cc["customFlag"] = 43
            cc_settings.write_bytes(json.dumps(updated_cc).encode())
            res2 = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(hub / "link_skills.ps1")],
                cwd=hub, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
            self.assertEqual(orig.read_bytes(), first_bytes)
            self.assertEqual(json.loads(cc_settings.with_name("settings.json.savebay.bak").read_bytes())["customFlag"], 43)
            self.assertTrue((fake_home / ".codex" / "skills" / "extra-skill").exists())

            # External valid hub-sync link from a second hub must NOT overwrite root OR Claude settings!
            cc_before_conflict = cc_settings.read_text(encoding="utf-8")
            hub2 = self._make_fake_hub(base / "work2" / "savebay2")
            res_conflict = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(hub2 / "link_skills.ps1")],
                cwd=hub2, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertNotEqual(res_conflict.returncode, 0)
            self.assertEqual(cc_settings.read_text(encoding="utf-8"), cc_before_conflict)
            self.assertEqual(
                (fake_home / ".config" / "agent-hub" / "root").read_text(encoding="utf-8").strip().lower(),
                hub.as_posix().lower(),
            )

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell")
    def test_relative_link_target_uses_link_parent(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            script = (self.REPO_ROOT / "link_skills.ps1").read_text(encoding="utf-8-sig")
            fn = script[script.index("function Get-NormalizedLinkTarget"):script.index("function Test-Belongs")]
            snippet = fn + r"""
$item = [pscustomobject]@{FullName=(Join-Path $env:USERPROFILE "nested\link.json"); Target="..\profiles\settings.json"}
if ((Get-NormalizedLinkTarget $item) -ne (($env:USERPROFILE -replace "\\","/") + "/profiles/settings.json")) { exit 8 }
"""
            res = subprocess.run(["powershell", "-NoProfile", "-Command", snippet],
                                 cwd=self.REPO_ROOT, env=dict(os.environ, HOME=td, USERPROFILE=str(base)),
                                 capture_output=True, timeout=20)
            self.assertEqual(res.returncode, 0, res.stderr)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell")
    def test_dependency_probe_failure_keeps_both_scripts(self):
        source = self.REPO_ROOT / "check_env.ps1"
        if not source.exists():
            source = self.REPO_ROOT.parent / "00_inbox/agent-hub-starter/check_env.ps1"
        if not source.is_file():
            self.skipTest("one-time installer already removed")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            hub = self._make_fake_hub(base / "hub")
            (hub / "_shared").mkdir()
            (hub / "_shared/README.md").write_bytes(b"shared")
            shutil.copyfile(self.REPO_ROOT / "hub-sync/discover.py", hub / "hub-sync/discover.py")
            env = dict(os.environ, HOME=td, USERPROFILE=td)
            env.pop("AGENT_HUB_ROOT", None)
            text = source.read_text(encoding="utf-8-sig")
            begin = text.index("$checkCode = @'") + len("$checkCode = @'")
            end = text.index("\n'@", begin)
            valid = dict.fromkeys("PIL fitz pdfplumber pypdf pptx xlsxwriter numpy matplotlib".split(), False)
            for payload, code in ((json.dumps(valid), 7), ("{broken", 0), ('{"PIL":true}', 0),
                                  (json.dumps(dict(valid, pptx=1)), 0), (json.dumps([valid]), 0)):
                test = text[:begin] + f"\nprint({payload!r})\nraise SystemExit({code})" + text[end:]
                (hub / "check_env.ps1").write_bytes(test.encode("utf-8-sig"))
                (hub / "check_env.sh").write_bytes(b"keep")
                res = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "./check_env.ps1"],
                                     cwd=hub, env=env, capture_output=True, timeout=30)
                self.assertEqual(res.returncode, 1, (res.stdout, res.stderr))
                self.assertTrue((hub / "check_env.ps1").exists())
                self.assertTrue((hub / "check_env.sh").exists())

    def test_sh_link_keeps_compound_mixed_hooks_original_and_conflicts(self):
        bash = WrapperTests._find_bash(self)
        if not bash:
            self.skipTest("bash unavailable")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            hub = self._make_fake_hub(base / "work/savebay")
            home = base / "home"
            for folder in (".claude", ".codex", ".gemini/config"):
                (home / folder).mkdir(parents=True)
            cfg = home / ".claude/settings.json"
            old = 'python -B -S "old repo/hub-sync/hook.py"'
            entries = [{"type": "command", "command": cmd} for cmd in [old, "echo audit", *COMPOUND]]
            initial = json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": entries, "custom": 4}]}}).encode()
            cfg.write_bytes(initial)
            cfg.chmod(0o600)
            codex = home / ".codex/AGENTS.md"
            custom = "# Agent Hub 接力（各工作区通用）\n\ncustom\n".encode()
            codex.write_bytes(custom)
            env = dict(os.environ, HOME=home.as_posix(), USERPROFILE=str(home), PYTHONUTF8="1")
            if os.name == "nt":
                env["PATH"] = r"C:\Program Files\Git\mingw64\bin;C:\Program Files\Git\usr\bin;" + env["PATH"]
            def run():
                return subprocess.run([bash, str(hub / "link_skills.sh"), "--include-all"],
                                      cwd=hub, env=env, capture_output=True, timeout=30)
            res = run()
            self.assertEqual(res.returncode, 0, (res.stdout, res.stderr))
            groups = json.loads(cfg.read_bytes())["hooks"]["UserPromptSubmit"]
            self.assertEqual(groups[0], {"hooks": entries[1:], "custom": 4})
            self.assertEqual(len(groups), 2)
            self.assertEqual(codex.read_bytes(), custom)
            orig = cfg.with_name(cfg.name + ".savebay.orig.bak")
            self.assertEqual(orig.read_bytes(), initial)
            if os.name != "nt":
                self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)
                self.assertEqual(orig.stat().st_mode & 0o777, 0o600)
            self.assertEqual((home / ".config/agent-hub/mode").read_bytes().strip(), b"all")
            hub = self._make_fake_hub(base / "another/savebay")
            saved = cfg.read_bytes()
            pointer = home / ".config/agent-hub/root"
            first = pointer.read_bytes()
            self.assertNotEqual(run().returncode, 0)
            self.assertEqual(pointer.read_bytes(), first)
            self.assertEqual(cfg.read_bytes(), saved)
            self.assertEqual(orig.read_bytes(), initial)

    def test_sh_update_hub_propagates_link_skills_nonzero_exit_code(self):
        bash = None
        if os.name != "nt":
            bash = shutil.which("bash")
        else:
            for c in (Path(r"C:\Program Files\Git\usr\bin\bash.exe"), Path(r"C:\Program Files\Git\bin\bash.exe")):
                if c.is_file():
                    bash = str(c)
                    break
        if not bash:
            self.skipTest("bash not available")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            hub = base / "hub"
            hub.mkdir()
            shutil.copyfile(self.REPO_ROOT / "update_hub.sh", hub / "update_hub.sh")
            (hub / "AGENTS.md").write_text("# SaveBay\n", encoding="utf-8")
            (hub / "hub-sync").mkdir()
            (hub / "hub-sync" / "upgrade.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
            (hub / "link_skills.sh").write_bytes(b"#!/usr/bin/env bash\nexit 7\n")
            (hub / "link_skills.sh").chmod(0o755)
            src = base / "src"
            src.mkdir()
            env = dict(os.environ)
            if os.name == "nt":
                env["PATH"] = r"C:\Program Files\Git\mingw64\bin;C:\Program Files\Git\usr\bin;" + env.get("PATH", "")
            res = subprocess.run(
                [bash, str(hub / "update_hub.sh"), "--local-source", src.as_posix()],
                cwd=hub, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertEqual(res.returncode, 7, res.stdout + res.stderr)

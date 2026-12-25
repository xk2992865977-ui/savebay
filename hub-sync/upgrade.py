"""Versioned framework updates. External client relinking runs after commit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from check import FileLock, atomic_write_bytes

# Reserved CLI outcome: rollback completed, but no new release was installed.
RECOVERED_EXIT = 10
MANIFEST = "hub-release.json"
TOP = {"AGENTS.md", "README.md", "LICENSE", "NOTICE", ".gitignore", ".gitattributes",
       "link_skills.sh", "link_skills.ps1", "update_hub.sh", "update_hub.ps1",
       "install_savebay.bat", "install_savebay.ps1", "install_savebay.command",
       "open_dashboard.bat", "open_dashboard.command", MANIFEST}
PREFIXES = ("hub-sync/", "_template/", "_tools/core/", "mcp/", ".claude-plugin/", "docs/")
INITIAL = {"_shared/README.md", "_tools/pro/README.md", "_tools/custom/README.md"}
REQUIRED = {"AGENTS.md", "hub-sync/SKILL.md", "hub-sync/check.py", "hub-sync/discover.py",
            "hub-sync/upgrade.py", "hub-sync/test_transactions.py", "hub-sync/test_check_search.py"}


def safe(root, name):
    if not name or any(c in name for c in "\\:") or any(
            part in ("", ".", "..", ".git", "__pycache__") or part.endswith((" ", "."))
            for part in name.split("/")):
        raise ValueError("Invalid path " + name)
    path = root / name
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Linked path " + name)
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def managed(name):
    return name in TOP or name in INITIAL or name == "_tools/README.md" or name.startswith(PREFIXES)


def stage_release(source, stage):
    manifest = safe(source, MANIFEST)
    raw = manifest.read_bytes()
    info = json.loads(raw)
    files = info["files"]
    if not info["version"] or not REQUIRED.issubset(files) or MANIFEST in files:
        raise ValueError("Incomplete release")
    if len({n.casefold() for n in files}) != len(files):
        raise ValueError("Duplicate release paths")
    for name, expected in files.items():
        src = safe(source, name)
        dst = safe(stage, name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if digest(dst) != expected:
            raise ValueError("Release hash mismatch " + name)
    (stage / MANIFEST).write_bytes(raw)
    return info


# Fast core unit suites verified on end-user upgrades when hub-sync/ changes.
# Heavy shell/PowerShell wrapper integration suites run during release builds and CI.
CORE_SMOKE_TARGETS = (
    ("test_discover.py", "test_discover"),
    ("test_check_search.py", "test_check_search"),
    ("test_transactions.py", "test_transactions"),
    ("test_hook.py", "test_hook"),
    ("test_v14_features.py", "test_v14_features"),
    ("test_upgrade.py", "test_upgrade.UpgradeTests"),
)


def smoke(root):
    env = {k: v for k, v in os.environ.items() if k != "AGENT_HUB_ROOT"}
    sync_dir = root / "hub-sync"
    targets = [mod for fname, mod in CORE_SMOKE_TARGETS if (sync_dir / fname).is_file()]
    if targets:
        cmd = [sys.executable, "-B", "-X", "utf8", "-m", "unittest", *targets]
        cwd = sync_dir
    else:
        cmd = [sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover", "-s", "hub-sync"]
        cwd = root
    subprocess.run(cmd, cwd=cwd, env=env, check=True, timeout=180)


def quick_sanity(root):
    """Sub-second sanity check when an update touches only docs/tools outside hub-sync/."""
    env = {k: v for k, v in os.environ.items() if k != "AGENT_HUB_ROOT"}
    for script, extra in (
        ("hub-sync/discover.py", ("--format", "json")),
        ("hub-sync/check.py", ("--check", "--no-scripts")),
    ):
        subprocess.run(
            [sys.executable, "-B", "-X", "utf8", script, "--root", str(root), *extra],
            cwd=root,
            env=env,
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=60,
        )


def install(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, data)
    if os.name != "nt":
        path.chmod(mode)


def journal(folder, info, state):
    info["state"] = state
    atomic_write_bytes(folder / "transaction.json", json.dumps(info, indent=2).encode())


def restore(root, folder, info):
    entries = list(reversed(info["changes"]))
    for item in entries:
        path = safe(root, item["name"])
        if digest(path) not in (item["old"], item["new"]):
            raise RuntimeError("Local edit prevents rollback " + item["name"])
        if item["old"] and digest(safe(folder, "files/" + item["name"])) != item["old"]:
            raise RuntimeError("Damaged backup " + item["name"])
    journal(folder, info, "restoring")
    for item in entries:
        path = safe(root, item["name"])
        if digest(path) == item["old"]:
            continue
        if item["old"] is None:
            path.unlink()
        else:
            install(path, safe(folder, "files/" + item["name"]).read_bytes(), item["mode"])
    journal(folder, info, "rolled_back")
    print("Rolled back", folder.name)


def update(root, source=None, dry=False, rollback=False):
    root = root.resolve(strict=True)
    backups = safe(root, ".hub-backups")
    with FileLock(root / MANIFEST):
        records = []
        for file in sorted(backups.glob("*/transaction.json"), reverse=True):
            info = json.loads(safe(backups, file.relative_to(backups).as_posix()).read_bytes())
            if info["state"] in ("applying", "restoring"):
                if dry:
                    raise RuntimeError("Interrupted upgrade requires recovery")
                restore(root, file.parent, info)
                print("Interrupted transaction recovered. Run again to update.")
                return "recovered"
            if info["state"] == "committed":
                records.append((file.parent, info))
        if rollback:
            if not records:
                raise ValueError("No backup available")
            if dry:
                print("Rollback preview", records[0][0])
            else:
                restore(root, *records[0])
            return

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve()
            release = stage_release(source.resolve(strict=True), stage)
            changes = []
            for name in sorted(release["files"]) + [MANIFEST]:
                if not managed(name):
                    continue
                dst = safe(root, name)
                top = name.split("/")[0]
                if name in INITIAL and dst.exists():
                    continue
                if "/" in name and top != "_template" and (root / top / "PROGRESS.md").exists():
                    continue
                old, new = digest(dst), digest(stage / name)
                if old != new:
                    print("Update" if old else "Add", name)
                    changes.append(dict(name=name, old=old, new=new,
                                        mode=dst.stat().st_mode & 0o777 if old else None))
            print("Version", release["version"], "changes", len(changes))
            if dry or not changes:
                return
            hub_sync_changed = any(item["name"].startswith("hub-sync/") for item in changes)
            if hub_sync_changed:
                smoke(stage)
            else:
                quick_sanity(stage)
            import time
            folder = backups / (str(time.time_ns()) + "-" + uuid.uuid4().hex[:8])
            folder.mkdir(parents=True)
            info = dict(version=release["version"], changes=changes)
            for item in changes:
                if item["old"]:
                    name = item["name"]
                    dest = safe(folder, "files/" + name)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(safe(root, name), dest)
                    if digest(dest) != item["old"]:
                        raise RuntimeError("Backup mismatch " + name)
            journal(folder, info, "applying")
            try:
                for item in changes:
                    name = item["name"]
                    dst = safe(root, name)
                    if digest(dst) != item["old"]:
                        raise RuntimeError("File changed during update " + name)
                    install(dst, (stage / name).read_bytes(), 0o755 if name.endswith((".sh", ".command")) else 0o644)
                    if digest(dst) != item["new"]:
                        raise RuntimeError("Verification failed " + name)
                # Test the installed code in isolation from private projects and local tests.
                if hub_sync_changed:
                    for name in release["files"]:
                        if name.startswith("hub-sync/"):
                            shutil.copyfile(safe(root, name), stage / name)
                    smoke(stage)
                else:
                    quick_sanity(stage)
                journal(folder, info, "committed")
                print("Backup", folder)
            except BaseException:
                restore(root, folder, info)
                raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--source", type=Path)
    action.add_argument("--rollback", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    outcome = update(args.root, args.source, args.dry_run, args.rollback)
    if outcome == "recovered":
        raise SystemExit(RECOVERED_EXIT)

"""Exercise the skill against disposable clones, without a user profile or network remote."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".agents/skills/oxo2-worktree/scripts/create_worktree.py"
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
PRINT_ENV = "import json, os; print(json.dumps(dict(os.environ)))"


class WorktreeFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.workspace = root / "O'Hara’s $dev 資料"
        self.repo = self.workspace / "renamed clone"
        self.remote = root / "source"
        self.remote.mkdir()
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("GIT_", "DIRENV_", "OXO", "SOLR_", "XDG_"))
        }
        self.env.update(
            HOME=str(root),
            USERPROFILE=str(root),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TERMINAL_PROMPT="0",
            PYTHONUTF8="1",
            POWERSHELL_TELEMETRY_OPTOUT="1",
            SOLR_SCRIPT="custom bin",
            JAVA_OPTS="-Xmx3G",
        )
        self.git(self.remote, "init", "-q", "-b", "dev")
        (self.remote / "oxo2-backend").mkdir()
        (self.remote / "oxo2-backend/pom.xml").touch()
        (self.remote / "oxo-config-test.json").write_text("{}")
        shutil.copy(ROOT / ".gitignore", self.remote)
        self.commit()
        self.git(root, "clone", "-q", str(self.remote), str(self.repo))

    def git(self, cwd, *args):
        return subprocess.check_output(
            ["git", *args], cwd=cwd, env=self.env, encoding="utf-8"
        ).strip()

    def commit(self):
        self.git(self.remote, "add", ".")
        self.git(
            self.remote,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "fixture",
        )

    def create(self, *args, cwd=None, fail=False):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd or self.repo,
            env=self.env,
            capture_output=True,
            check=False,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode == 0, not fail, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if fail:
            return result.stderr
        return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


class WorktreeTest(WorktreeFixture):
    def activated(self, checkout, command):
        return json.loads(
            subprocess.check_output(command, cwd=checkout, env=self.env, encoding="utf-8-sig")
        )

    def test_fresh_clone_fetches_and_isolates_state_and_configuration(self):
        (self.remote / "change").touch()
        self.commit()
        values = self.create("feature", cwd=self.workspace)
        checkout = self.workspace / "worktrees/feature"
        state = self.workspace / "worktree-state/feature"
        self.assertEqual(
            self.git(checkout, "rev-parse", "HEAD"), self.git(self.remote, "rev-parse", "HEAD")
        )
        self.assertEqual(self.git(checkout, "branch", "--show-current"), "feature")
        self.assertEqual(self.git(self.repo, "branch", "--show-current"), "dev")
        for path in (self.repo, checkout):
            self.assertEqual(self.git(path, "status", "--porcelain"), "")
        for name in (".envrc", "AGENTS.md", ".codex/config.toml"):
            self.assertFalse((checkout / name).exists())
        self.assertEqual(values["OXO2_CONFIG"], str(checkout / "oxo-config-test.json"))
        self.assertEqual((checkout / "oxo-config-test.json").read_text(), "{}")
        for key, directory in [
            ("OXO2_DATA", "data"),
            ("OXO2_DATA_TEST", "test-data"),
            ("SOLR_HOME", "solr-data"),
            ("SOLR_HOME_TEST", "test-solr-data"),
            ("NEXTFLOW_DIR", "nextflow"),
            ("SOLR_LOGS_DIR", "solr-logs"),
        ]:
            self.assertEqual(values[key], str(state / directory))
            self.assertTrue((state / directory).is_dir())
        index = int((checkout / ".worktree-index").read_text())
        self.assertGreater(index, 0)
        self.assertEqual(values["WORKTREE_INDEX"], str(index))
        base = 20000 + index * 100
        for key, offset in [
            ("OXO_FRONTEND_PORT", 0),
            ("OXO2_BACKEND_PORT", 10),
            ("SOLR_PORT", 83),
            ("SOLR_PORT_TEST", 84),
        ]:
            self.assertEqual(int(values[key]), base + offset)
        self.assertEqual(values["SOLR_URL"], f"http://localhost:{base + 83}/solr")
        self.assertEqual(values["OXO2_SOLR_HOST"], values["SOLR_URL"])
        self.assertEqual(values["OXO2_SOLR_HOST_TEST"], f"http://localhost:{base + 84}/solr")
        self.assertEqual(values["OXO_BACKEND_URL"], f"http://localhost:{base + 10}")
        self.assertEqual(values["OXO_PUBLIC_URL"], "/")

    @unittest.skipIf(os.name == "nt", "Use native PowerShell on Windows")
    def test_bash_activation_preserves_tool_settings(self):
        values = self.create("bash-test")
        checkout = self.workspace / "worktrees/bash-test"
        actual = self.activated(
            checkout,
            [
                "bash",
                "-c",
                '. .oxo2/activate.sh && exec "$@"',
                "bash",
                sys.executable,
                "-c",
                PRINT_ENV,
            ],
        )
        for key in [*values, "JAVA_OPTS", "SOLR_SCRIPT", "PATH"]:
            self.assertEqual(actual[key], values.get(key, self.env.get(key)))

    @unittest.skipUnless(POWERSHELL, "PowerShell is unavailable")
    def test_powershell_activation_preserves_tool_settings(self):
        values = self.create("ps-test")
        checkout = self.workspace / "worktrees/ps-test"
        actual = self.activated(
            checkout,
            [
                POWERSHELL,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    "$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                    ". ./.oxo2/activate.ps1; [Environment]::GetEnvironmentVariables() | ConvertTo-Json -Compress"
                ),
            ],
        )
        for key in [*values, "JAVA_OPTS", "SOLR_SCRIPT"]:
            self.assertEqual(actual[key], values.get(key, self.env.get(key)))

    @unittest.skipUnless(shutil.which("direnv") and os.name != "nt", "direnv is optional")
    def test_direnv_opt_in(self):
        values = self.create("direnv-test", "--direnv")
        checkout = self.workspace / "worktrees/direnv-test"
        actual = self.activated(checkout, ["direnv", "exec", ".", sys.executable, "-c", PRINT_ENV])
        for key, value in values.items():
            self.assertEqual(actual[key], value)

    def test_missing_direnv_only_blocks_explicit_opt_in(self):
        self.env["PATH"] = str(Path(shutil.which("git")).parent)
        if shutil.which("direnv", path=self.env["PATH"]):
            self.skipTest("direnv is installed alongside Git")
        self.assertIn("direnv", self.create("manual", "--direnv", fail=True))
        self.create("manual", "--offline")

    def test_dry_run_never_fetches_or_writes(self):
        self.git(self.repo, "remote", "set-url", "origin", "missing")
        before = set(self.workspace.rglob("*"))
        self.env["PYTHONIOENCODING"] = "cp1252"
        preview = self.create("preview", "--dry-run")
        self.assertIn("WORKTREE_INDEX", preview)
        self.assertEqual(preview["OXO2_DATA"], str(self.workspace / "worktree-state/preview/data"))
        self.assertEqual(before, set(self.workspace.rglob("*")))
        self.assertEqual(self.git(self.repo, "branch", "--list", "preview"), "")

    def test_failed_fetch_and_offline_fallback(self):
        self.git(self.repo, "remote", "set-url", "origin", "missing")
        self.create("offline", fail=True)
        self.assertFalse((self.workspace / "worktrees").exists())
        self.create("offline", "--offline")
        self.create("local", "--offline", "--base", "dev")
        self.create("unknown", "--offline", "--base", "missing", fail=True)
        self.assertFalse((self.workspace / "worktrees/unknown").exists())

    def test_custom_remote_workspace_and_host_path(self):
        self.git(self.repo, "remote", "rename", "origin", "upstream")
        self.git(self.remote, "branch", "topic/branch")
        workspace = self.workspace / "shared"
        path = self.workspace / "host/feature/project"
        values = self.create(
            "feature",
            "--repo",
            str(self.repo),
            "--workspace",
            str(workspace),
            "--path",
            str(path),
            "--base",
            "upstream/topic/branch",
            cwd=self.remote,
        )
        self.assertEqual(values["OXO2_CONFIG"], str(path / "oxo-config-test.json"))
        self.assertEqual(values["OXO2_DATA"], str(workspace / "worktree-state/feature/data"))
        self.assertTrue((path / ".worktree-index").is_file())

    def test_legacy_index_and_occupied_port_are_skipped_from_linked_checkout(self):
        legacy = self.workspace / "worktrees/legacy"
        self.git(self.repo, "worktree", "add", "-q", "-b", "legacy", str(legacy))
        proposed = self.create("next", "--dry-run")
        (legacy / ".worktree-index").write_text(proposed["WORKTREE_INDEX"] + "\n")
        second = self.create("next", "--dry-run")
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", int(second["SOLR_PORT_TEST"])))
            occupied.listen()
            third = self.create("next", cwd=legacy / "oxo2-backend")
        self.assertGreater(int(third["WORKTREE_INDEX"]), int(second["WORKTREE_INDEX"]))
        self.assertGreater(int(second["WORKTREE_INDEX"]), int(proposed["WORKTREE_INDEX"]))
        self.assertEqual(third["OXO2_DATA"], str(self.workspace / "worktree-state/next/data"))
        self.assertEqual(self.create("reuse")["WORKTREE_INDEX"], second["WORKTREE_INDEX"])

    def test_concurrent_creations_claim_distinct_blocks(self):
        with ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(self.create, ["first", "second", "third"]))
        self.assertEqual(len({result["WORKTREE_INDEX"] for result in results}), 3)

    def test_rejects_overlap_and_invalid_parent_before_creating_branch(self):
        self.create("nested", "--workspace", str(self.repo), fail=True)
        self.create("nested", "--path", str(self.workspace / "worktree-state/nested"), fail=True)
        blocked = self.workspace / "file"
        blocked.write_text("keep")
        error = self.create("nested", "--workspace", str(blocked), fail=True)
        self.assertIn(f"Expected a directory at {blocked}", error)
        self.assertNotIn("sandbox", error)
        self.assertEqual(blocked.read_text(), "keep")
        self.assertEqual(self.git(self.repo, "branch", "--list", "nested"), "")

    def test_failed_git_add_releases_empty_destinations(self):
        self.git(self.repo, "branch", "topic/existing")
        self.create("topic", fail=True)
        self.assertFalse((self.workspace / "worktrees/topic").exists())
        self.assertFalse((self.workspace / "worktree-state/topic").exists())
        self.assertEqual(
            self.git(self.repo, "branch", "--list", "topic/existing"), "topic/existing"
        )

    def test_registered_but_missing_worktree_is_left_alone(self):
        existing = self.workspace / "worktrees/missing"
        self.git(self.repo, "worktree", "add", "-q", "-b", "other", str(existing))
        existing.rename(self.workspace / "moved")
        self.assertIn("registered", self.create("missing", fail=True))
        self.assertFalse(existing.exists())
        self.assertEqual(self.git(self.repo, "branch", "--list", "missing"), "")

    def test_invalid_names_and_existing_destinations_are_preserved(self):
        for name in [
            "../outside",
            "a/b",
            "a\\b",
            "CON.txt",
            "nul",
            "Lpt2",
            "x.",
            "bad:name",
            "bad..ref",
            "two words",
            "HEAD",
            "dev",
        ]:
            with self.subTest(name=name):
                self.create(name, fail=True)
        self.assertFalse((self.workspace / "worktrees").exists())
        for directory in ["worktrees", "worktree-state"]:
            target = self.workspace / directory / directory
            target.mkdir(parents=True)
            (target / "keep").write_text("original")
            self.create(directory, fail=True)
            self.assertEqual((target / "keep").read_text(), "original")
            self.assertEqual(self.git(self.repo, "branch", "--list", directory), "")
        self.create("new")
        self.create("new", fail=True)

    def test_rejects_ambiguous_or_unrelated_checkout(self):
        self.git(self.workspace, "clone", "-q", str(self.remote), "second")
        self.assertIn("--repo", self.create("ambiguous", cwd=self.workspace, fail=True))
        self.create("outside", "--repo", str(self.workspace), fail=True)
        self.create("selected", "--repo", str(self.repo), cwd=self.workspace)

    def test_rejects_tracked_setup_files_before_adding_worktree(self):
        (self.remote / ".envrc").write_text("unexpected")
        self.git(self.remote, "add", "-f", ".envrc")
        self.commit()
        self.create("unsafe", fail=True)
        self.assertEqual(self.git(self.repo, "branch", "--list", "unsafe"), "")

    @unittest.skipIf(
        os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0,
        "Requires Unix user permissions",
    )
    def test_permission_failure_does_not_overwrite_anything(self):
        self.create("source")
        source = self.workspace / "worktrees/source"
        restricted = self.workspace / "restricted"
        restricted.mkdir(mode=0o500)
        self.addCleanup(restricted.chmod, 0o700)
        args = ("blocked", "--workspace", str(restricted), "--offline")
        for options in [("--dry-run",), ()]:
            error = self.create(*args, *options, cwd=source, fail=True)
            self.assertIn(f"Check write access to {restricted}", error)
            self.assertIn("sandbox", error)
            self.assertEqual(list(restricted.iterdir()), [])
            self.assertEqual(self.git(self.repo, "branch", "--list", "blocked"), "")
            self.assertNotIn("[blocked]", self.git(self.repo, "worktree", "list"))

        restricted.chmod(0o700)
        self.create(*args, cwd=source)
        self.assertEqual(self.git(source, "branch", "--show-current"), "source")
        self.assertTrue((restricted / "worktrees/blocked/.worktree-index").is_file())


if __name__ == "__main__":
    unittest.main()

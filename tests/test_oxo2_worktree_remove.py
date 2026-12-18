"""Run all destructive tests in a new disposable clone for every test case."""

import os
import shutil
import socket
import subprocess
import sys
import unittest

from test_oxo2_worktree import ROOT, WorktreeFixture

SCRIPT = ROOT / ".agents/skills/oxo2-worktree-remove/scripts/remove_worktree.py"


class RemoveWorktreeTest(WorktreeFixture):
    def setUp(self):
        super().setUp()
        self.checkout = self.workspace / "worktrees/topic"
        self.state = self.workspace / "worktree-state/topic"

    def remove(self, *args, cwd=None, fail=False, script=SCRIPT):
        result = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd or self.repo,
            capture_output=True,
            encoding="utf-8",
            env=self.env,
            check=False,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode == 0, not fail, output)
        self.assertNotIn("Traceback", output)
        return output

    def assert_preserved(self):
        self.assertTrue(self.checkout.is_dir())
        self.assertTrue(self.state.is_dir())
        self.git(self.repo, "show-ref", "--verify", "refs/heads/topic")

    def test_list_and_preview_are_read_only(self):
        self.create("topic")
        (self.state / "data/index").write_bytes(b"12345")
        before = set(self.workspace.rglob("*"))
        self.assertIn("[topic]", self.remove(cwd=self.workspace))
        self.remove("--execute", fail=True)
        for options in [(), ("--dry-run",)]:
            preview = self.remove("topic", *options)
            self.assertIn("5 bytes", preview)
            self.assertIn(str(self.checkout), preview)
            self.assertIn(str(self.state), preview)
            self.assertIn("Preview only", preview)
        self.remove("topic", "--dry-run", "--execute", fail=True)
        self.remove("topic", "--exec", fail=True)
        self.assertEqual(set(self.workspace.rglob("*")), before)
        self.assert_preserved()

    def test_removes_only_requested_worktree_and_releases_index(self):
        first = self.create("topic")
        self.create("other")
        (self.state / "data/index").write_text("only this file")
        other_state = self.workspace / "worktree-state/other/data/keep"
        other_state.write_text("keep")
        other = self.workspace / "worktrees/other"
        result = self.remove("topic", "--execute", cwd=other / "oxo2-backend")
        self.assertIn("[other]", result)
        self.assertEqual(other_state.read_text(), "keep")
        self.assertFalse(self.checkout.exists())
        self.assertFalse(self.state.exists())
        self.assertEqual(self.git(self.repo, "branch", "--list", "topic"), "")
        self.assertNotIn("[topic]", self.git(self.repo, "worktree", "list"))
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.create("reuse")["WORKTREE_INDEX"], first["WORKTREE_INDEX"])

    def test_session_can_preview_inside_then_return_and_remove(self):
        origin = self.repo / "oxo2-backend"
        self.create("topic", cwd=origin)
        inside = self.checkout / "oxo2-backend"
        preview = self.remove("topic", "--dry-run", "--session-dir", str(inside), cwd=inside)
        self.assertIn(str(self.repo), preview)
        self.assertIn(str(self.state), preview)
        self.assertIn("Return", preview)
        self.assert_preserved()

        # Model a host return that keeps the checkout. Recheck changes made during the switch.
        outside = ("topic", "--repo", str(self.repo), "--session-dir", str(origin))
        change = inside / "work-in-progress"
        change.touch()
        self.assertIn("work-in-progress", self.remove(*outside, "--dry-run", cwd=origin, fail=True))
        self.remove(*outside, "--execute", cwd=origin, fail=True)
        self.assert_preserved()
        change.unlink()
        self.remove(*outside, "--dry-run", cwd=origin)
        self.remove(*outside, "--execute", cwd=origin)
        self.assertEqual(self.git(origin, "branch", "--show-current"), "dev")
        self.assertFalse(self.checkout.exists())
        self.assertFalse(self.state.exists())

    def test_outside_command_cannot_delete_live_session_or_its_runner(self):
        self.create("topic")
        for active in [self.checkout, self.checkout / "oxo2-backend", self.state / "data"]:
            args = ("topic", "--session-dir", str(active))
            self.assertIn("Return", self.remove(*args, "--dry-run"))
            self.assertIn("Leave", self.remove(*args, "--execute", fail=True))
        # Reporting the outside session cannot override the actual cwd or helper path.
        args = ("topic", "--session-dir", str(self.repo), "--execute")
        self.assertIn("Leave", self.remove(*args, cwd=self.checkout, fail=True))
        for skill in ("oxo2-worktree", "oxo2-worktree-remove"):
            scripts = ".agents/skills/" + skill + "/scripts"
            shutil.copytree(ROOT / scripts, self.checkout / scripts)
        inside_script = self.checkout / SCRIPT.relative_to(ROOT)
        self.assertIn("Leave", self.remove(*args, script=inside_script, fail=True))
        self.assert_preserved()

    def test_rejects_unverifiable_session_directory(self):
        self.create("topic")
        for path in [".", self.repo / "missing", self.repo / "oxo-config-test.json"]:
            self.remove("topic", "--session-dir", str(path), "--execute", fail=True)
            self.assert_preserved()

    @unittest.skipIf(os.name == "nt", "Symlink creation on Windows may require privileges")
    def test_session_alias_into_checkout_is_protected(self):
        self.create("topic")
        alias = self.workspace / "current"
        alias.symlink_to(self.checkout / "oxo2-backend", target_is_directory=True)
        result = self.remove("topic", "--session-dir", str(alias), "--execute", fail=True)
        self.assertIn("Leave", result)
        self.assert_preserved()

    def test_custom_checkout_workspace_and_cached_base(self):
        workspace = self.workspace / "different workspace"
        checkout = self.workspace / "host/topic/project"
        self.git(self.repo, "remote", "rename", "origin", "upstream")
        options = ("--path", str(checkout), "--workspace", str(workspace), "--base", "upstream/dev")
        self.create("topic", *options)
        unrelated = self.workspace / "worktree-state/topic"
        unrelated.mkdir(parents=True)
        self.remove("topic", "--path", str(checkout), "--execute", fail=True)
        self.assertTrue(unrelated.is_dir())
        self.assertTrue(checkout.is_dir())
        self.git(self.repo, "remote", "set-url", "upstream", "missing")
        self.remove("topic", *options, "--execute", "--repo", str(self.repo), cwd=self.remote)
        self.assertFalse(checkout.exists())
        self.assertFalse((workspace / "worktree-state/topic").exists())
        self.assertTrue(unrelated.is_dir())

    def test_rejects_main_current_state_and_wrong_repository(self):
        self.create("topic")
        self.remove("dev", "--path", str(self.repo), "--execute", fail=True)
        self.remove("topic", "--repo", str(self.remote), "--execute", fail=True)
        for location in (self.checkout, self.checkout / "oxo2-backend", self.state / "data"):
            self.assertIn(
                "Leave",
                self.remove(
                    "topic", "--execute", "--repo", str(self.repo), cwd=location, fail=True
                ),
            )
        for name in ["..", "../topic", "topic/other", "a\\b", "NUL", "-d"]:
            self.remove(name, "--execute", fail=True)
        self.assert_preserved()

    def test_rejects_locked_detached_and_switched_worktrees(self):
        self.create("topic")
        self.git(self.repo, "worktree", "lock", str(self.checkout))
        self.remove("topic", "--execute", fail=True)
        self.git(self.repo, "worktree", "unlock", str(self.checkout))
        self.git(self.checkout, "checkout", "-q", "--detach")
        self.remove("topic", "--execute", fail=True)
        self.git(self.checkout, "checkout", "-qb", "different")
        self.remove("topic", "--execute", fail=True)
        self.assert_preserved()

    def test_rechecks_dirty_files_even_after_clean_preview(self):
        self.create("topic")
        self.remove("topic", "--dry-run")
        path = self.checkout / "untracked"
        path.write_text("keep")
        self.assertIn("?? untracked", self.remove("topic", "--execute", fail=True))
        self.git(self.checkout, "add", "untracked")
        self.assertIn("A  untracked", self.remove("topic", "--execute", fail=True))
        (self.checkout / "oxo-config-test.json").write_text("edited")
        self.assertIn(
            " M oxo-config-test.json", self.remove("topic", "--execute", "--keep-branch", fail=True)
        )
        self.assertEqual(path.read_text(), "keep")
        self.assert_preserved()

    def test_claude_placeholders_only_suggest_a_read_only_retry(self):
        self.create("topic")
        (self.checkout / ".claude").mkdir()
        # Keep the observed sandbox paths independent of the helper's recognition list.
        paths = [
            self.checkout / name
            for name in (
                ".bash_profile",
                ".bashrc",
                ".gitconfig",
                ".gitmodules",
                ".mcp.json",
                ".profile",
                ".ripgreprc",
                ".zprofile",
                ".zshrc",
                ".idea",
                ".vscode",
                ".claude/agents",
                ".claude/commands",
                ".claude/hooks",
                ".claude/launch.json",
                ".claude/loop.md",
                ".claude/output-styles",
                ".claude/routines",
                ".claude/scheduled_tasks.json",
                ".claude/settings.json",
                ".claude/settings.local.json",
                ".claude/skills",
                ".claude/workflows",
            )
        ]
        for path in paths:
            path.touch()

        inside = ("topic", "--session-dir", str(self.checkout), "--dry-run")
        preview = self.remove(*inside, cwd=self.checkout, fail=True)
        self.assertIn("Removal blocked", preview)
        self.assertIn("Possible Claude sandbox placeholders", preview)
        self.assertIn("?? .claude/skills", preview)
        self.assertIn("?? .claude/settings.local.json", preview)
        self.assertNotIn("--execute", preview)

        # A developer's Git excludes may hide local settings but leave project settings visible.
        with (self.repo / ".git/info/exclude").open("a", encoding="utf-8") as excludes:
            excludes.write("\n/.claude/settings.local.json\n")
        preview = self.remove(*inside, cwd=self.checkout, fail=True)
        self.assertIn("!! .claude/settings.local.json", preview)
        self.assertIn("?? .claude/settings.json", preview)
        self.assertIn("Possible Claude sandbox placeholders", preview)
        self.assertNotIn(
            "Possible Claude sandbox placeholders", self.remove("topic", "--execute", fail=True)
        )
        self.assert_preserved()
        self.assertTrue(all(path.is_file() for path in paths))

        # Simulate the sandbox tearing down its own placeholders between commands.
        for path in paths:
            path.unlink()
        self.assertIn("Return", self.remove(*inside, cwd=self.checkout))
        self.assertIn("Leave", self.remove("topic", "--execute", cwd=self.checkout, fail=True))
        self.remove("topic", "--dry-run")
        # Even one genuine empty file created after a clean preview must block execution.
        paths[0].touch()
        self.assertIn("?? .bash_profile", self.remove("topic", "--execute", fail=True))
        self.assertTrue(paths[0].is_file())
        self.assert_preserved()

    def test_claude_placeholders_can_recur_after_return_to_linked_checkout(self):
        self.create("source")
        origin = self.workspace / "worktrees/source"
        self.create("topic", cwd=origin)
        data = self.state / "data/index"
        data.write_bytes(b"saved index")
        (self.checkout / ".claude").mkdir()
        placeholders = [self.checkout / p for p in (".mcp.json", ".claude/settings.json")]
        options = ("topic", "--repo", str(origin), "--keep-state")

        # Model the two sandboxed previews and their independently authorised clean repeats.
        for session in (self.checkout, origin):
            args = (*options, "--session-dir", str(session), "--dry-run")
            for path in placeholders:
                path.touch()
            blocked = self.remove(*args, cwd=session, fail=True)
            self.assertIn("Possible Claude sandbox placeholders", blocked)
            self.assertIn("fresh approval", blocked)
            self.assertNotIn("--execute", blocked)
            self.assert_preserved()
            for path in placeholders:
                path.unlink()  # Simulate sandbox teardown, never done by the helper.
            clean = self.remove(*args, cwd=session)
            self.assertIn("State: keep", clean)
            self.assertEqual("Return" in clean, session == self.checkout)
            self.assert_preserved()

        self.remove(*options, "--session-dir", str(origin), "--execute", cwd=origin)
        self.assertFalse(self.checkout.exists())
        self.assertEqual(self.git(origin, "branch", "--list", "topic"), "")
        self.assertEqual(self.git(origin, "branch", "--show-current"), "source")
        self.assertEqual(data.read_bytes(), b"saved index")

    def test_real_changes_alongside_placeholders_block_without_suggesting_a_retry(self):
        self.create("topic")
        (self.checkout / ".claude").mkdir()
        (self.checkout / ".bashrc").touch()
        for name in (
            "some-arbitrary-change.txt",
            ".claude/notes.txt",
            ".claude/settings.json",
            ".claude/settings.local.json",
            ".gitconfig",
        ):
            with self.subTest(name=name):
                path = self.checkout / name
                path.write_text("preserve")
                result = self.remove("topic", "--dry-run", fail=True)
                self.assertIn("?? " + name, result)
                self.assertNotIn("Possible Claude sandbox placeholders", result)
                self.remove("topic", "--execute", "--keep-branch", "--keep-state", fail=True)
                self.assertEqual(path.read_text(), "preserve")
                self.assert_preserved()
                path.unlink()
        self.git(self.checkout, "add", ".bashrc")
        self.assertNotIn("Possible Claude sandbox placeholders", self.remove("topic", fail=True))
        self.assert_preserved()

    def test_unmerged_commit_is_protected_even_if_tracking_a_pushed_topic(self):
        # Keep the session rooted in the workspace. Only work commands target the checkout.
        self.create("topic", cwd=self.workspace)
        (self.checkout / "result").write_text("feature work")
        self.git(self.checkout, "add", "result")
        self.git(
            self.checkout,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-q",
            "-m",
            "unique work",
        )
        head = self.git(self.checkout, "rev-parse", "HEAD")
        self.git(self.repo, "update-ref", "refs/remotes/origin/topic", head)
        self.git(self.checkout, "branch", "--set-upstream-to", "origin/topic")
        self.assertIn("unique work", self.remove("topic", "--execute", fail=True))
        self.remove("topic", "--base", "missing", "--execute", fail=True)
        self.assert_preserved()
        args = ("topic", "--session-dir", str(self.workspace), "--keep-branch")
        self.remove(*args, "--dry-run", cwd=self.workspace)
        self.remove(*args, "--execute", cwd=self.workspace)
        self.assertFalse(self.checkout.exists())
        self.assertEqual(self.git(self.repo, "rev-parse", "topic"), head)
        self.assertEqual(self.git(self.repo, "show", "topic:result"), "feature work")
        self.assertEqual(self.git(self.repo, "branch", "--show-current"), "dev")
        self.assertFalse(self.state.exists())

    def test_keep_state_preserves_data_without_retaining_the_branch(self):
        self.create("topic")
        data = self.state / "data/keep"
        data.write_text("saved")
        self.remove("topic", "--execute", "--keep-state")
        self.assertFalse(self.checkout.exists())
        self.assertEqual(self.git(self.repo, "branch", "--list", "topic"), "")
        self.create("topic", fail=True)
        self.assertEqual(data.read_text(), "saved")

    def test_git_branch_refusal_is_detected_before_removing_the_checkout(self):
        self.create("topic")
        self.git(
            self.checkout,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "merged elsewhere",
        )
        self.git(self.repo, "branch", "integration", "topic")
        self.assertIn(
            "--keep-branch", self.remove("topic", "--base", "integration", "--execute", fail=True)
        )
        self.assert_preserved()

    def test_legacy_index_with_envrc_and_already_absent_state(self):
        self.git(self.repo, "worktree", "add", "-q", "-b", "topic", str(self.checkout))
        self.remove("topic", "--execute", fail=True)
        index = self.create("preview", "--dry-run")["WORKTREE_INDEX"]
        (self.checkout / ".worktree-index").write_text(index)
        (self.checkout / ".envrc").write_text("exit 1")
        self.remove("topic", "--execute")
        self.assertFalse(self.checkout.exists())
        self.assertFalse(self.state.exists())

    def test_rejects_invalid_marker_and_mismatched_activation(self):
        values = self.create("topic")
        marker = self.checkout / ".worktree-index"
        for invalid in ("0", "invalid", "9999"):
            marker.write_text(invalid)
            self.remove("topic", "--execute", fail=True)
        marker.write_text(values["WORKTREE_INDEX"])
        (self.checkout / ".oxo2/activate.sh").write_text("exit 0")
        self.remove("topic", "--execute", fail=True)
        self.assert_preserved()

    def test_busy_port_blocks_cleanup(self):
        values = self.create("topic")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", int(values["SOLR_PORT"])))
            listener.listen()
            self.assertIn(values["SOLR_PORT"], self.remove("topic", "--execute", fail=True))
            (self.checkout / ".bashrc").touch()
            preview = self.remove("topic", "--dry-run", fail=True)
            self.assertIn(values["SOLR_PORT"], preview)
            self.assertNotIn("Possible Claude sandbox placeholders", preview)
        self.assert_preserved()

    @unittest.skipIf(os.name == "nt", "Symlink creation on Windows may require privileges")
    def test_rejects_redirected_state_and_never_follows_child_links(self):
        self.create("topic")
        outside = self.workspace / "outside"
        outside.mkdir()
        keep = outside / "keep"
        keep.write_text("preserve")
        saved = self.state.with_name("saved")
        self.state.rename(saved)
        self.state.symlink_to(outside, target_is_directory=True)
        self.remove("topic", "--execute", fail=True)
        self.assert_preserved()
        self.state.unlink()
        saved.rename(self.state)
        (self.state / "data/link").symlink_to(outside, target_is_directory=True)
        (self.state / "logs").symlink_to(keep)
        self.remove("topic", "--execute")
        self.assertEqual(keep.read_text(), "preserve")

    def test_rejects_nested_repository_in_state(self):
        self.create("topic")
        self.git(self.state / "data", "init", "-q")
        self.remove("topic", "--execute", fail=True)
        self.assert_preserved()


if __name__ == "__main__":
    unittest.main()

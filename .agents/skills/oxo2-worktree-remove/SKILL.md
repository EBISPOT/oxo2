---
name: oxo2-worktree-remove
description: Preview or remove a named OxO2 worktree, its local branch and private state, including a worktree created in the same session. Use for /oxo2-worktree-remove NAME or requests to clean up a provisioned OxO2 worktree.
---

# Remove an OxO2 worktree

Use the [removal helper](scripts/remove_worktree.py) with Python 3.10+ and Git. Keep the sibling
`oxo2-worktree` skill alongside this one. Both use the same repository discovery and lock.

## Identify and preview

1. Use the original feature name. If missing, run the helper without a name to list worktrees
   and ask which branch the developer means. Never remove the main checkout.
2. Prefer the trusted helper from the location where the session started. Recover the source
   checkout, main checkout, workspace, base and target paths from the creation report and
   verify them with `git worktree list --porcelain`. Resolve relative arguments before leaving
   any directory. Never guess the target from the current directory's basename.
3. Check the **live session directory** using host metadata or a fresh working-directory
   query without a command-specific directory override. Always pass its absolute path
   as `--session-dir`, even when launching the helper elsewhere. If you cannot establish
   the live directory, stop before execution.
4. Preview from the current session, including from inside the target. For example, with
   the original helper's absolute path and each argument quoted separately, run

   ```sh
   python3 "$HELPER" "$NAME" --repo "$SOURCE" --session-dir "$SESSION_DIR" --dry-run
   ```

   Use `py -3` or `python` on Windows. Repeat the original `--workspace DIR`, `--path DIR`
   and `--base BRANCH` when applicable. With no explicit base the helper checks cached
   `origin/dev`, then local `dev`. Include `--keep-branch` or `--keep-state` when requested.

5. Report the checkout, branch, index, state path and size, and any ignored files worth
   saving. State can contain a loaded Solr index. Show dirty files and unmerged commits.
   For a sandboxed Claude preview reporting `Possible Claude sandbox placeholders`, follow
   the read-only check below. For any other failure or ambiguity, stop in place. Never
   force removal, change Git tracking or stop unrelated services. If the developer
   changes the scope, preview again with the chosen options. On a preview-only request,
   stop after reporting the result without leaving the worktree.

## Claude Code sandbox placeholders

Only use this check when the **sandboxed preview** reports the placeholder message.
The paths might be real work. Never ignore, delete, stash or stage them to pass the check.

1. Stay in the live session directory. Show the suspect paths and ask the developer for
   permission to repeat just the same `--dry-run` once outside Claude's sandbox. Explain
   that the sandbox can temporarily create these entries while a command runs.
2. If approved and the host permits it, use Claude's per-command permission mechanism.
   Use the same trusted helper from the original installation, target, absolute paths,
   live `--session-dir` and flags. Run only the preview. Never change sandbox settings,
   exclusions or Git ignore rules. If unavailable or declined, stop with removal blocked.
3. Compare both reports. Require the same target, branch, index and state, disappearance
   of the suspect entries and a successful full preview. If any path persists, any check
   fails or the result is uncertain, stop and report it. Do not retry in a loop.

Permission for a preview never covers `--execute`. For a requested removal, continue
only after a clean preview. Resume normal sandboxing for the return, fresh preview and
execution. If execution is blocked, stop without bypassing the sandbox.

## Return in the same session

For an authorised removal, stop targeting the feature checkout for work. Leave other
worktrees alone. If the session already lives outside the target and its state, stay there.

- **Claude Code:** If the session entered this exact checkout with `EnterWorktree`, call
  `ExitWorktree` with `{"action":"keep"}`. Verify the returned original directory. Never
  select its removal or discard options. The OxO2 helper owns cleanup.
- **Codex:** End per-command work in the target and resume at the chat's original directory.
  If the host actually moved the chat, use a supported return that preserves both Git
  checkouts and the branch. Do not use a Git Handoff that transfers the branch, detach
  HEAD or change branches to make removal pass.

Verify the live directory again without an override. A child shell's `cd`, a command's
working directory and `--repo` cannot move the parent session. If a required return fails,
the session is still inside the checkout or state, or the helper only exists inside the
target, stop and explain what must be left in place. Never delete the active directory.

## Recheck and remove

From outside both paths, use a fresh shell and an outside copy of the original helper.
After a return, repeat the preview with the new live `--session-dir` and the same absolute
paths and options. Verify the same repository, branch, checkout, index and state. Stop on
any mismatch or new blocker. If the scope has changed, report it before proceeding.

In Codex, if this chat attached the target, use `list_attachments` and `remove_attachment`
when available to unlink only the exact worktree path immediately before execution.
Unlinking leaves the checkout on disk. Verify the live directory is still outside. If
cleanup fails and the same checkout is still registered and intact, restore that link.

Only for a requested removal, repeat the reviewed command with `--execute` in place of
`--dry-run`. The helper rechecks the target and uses Git's safe worktree and local branch
deletion before removing verified state, subject to the retention flags. Never run a
separate recursive delete. On failure report what succeeded and what remains.

Report what was removed or kept, the remaining checkouts and state directories, and the
session's current directory. Continue in that session without the removed worktree's
environment. Removing the checkout releases its index. Leave remote branches and personal
settings alone.

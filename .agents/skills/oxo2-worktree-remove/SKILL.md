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
4. Start each preview with normal permissions, including from inside the target. With
   the original helper's absolute path and each argument quoted separately, run

   ```sh
   python3 "$HELPER" "$NAME" --repo "$SOURCE" --session-dir "$SESSION_DIR" --dry-run
   ```

   Use `py -3` or `python` on Windows. Repeat the original `--workspace DIR`, `--path DIR`
   and `--base BRANCH` when applicable. With no explicit base the helper checks cached
   `origin/dev`, then local `dev`. Include `--keep-branch` or `--keep-state` when requested.

5. Report the checkout, branch, index, state path and size, and any ignored files worth
   saving. State can contain a loaded Solr index. Show dirty files and unmerged commits.
   If a sandboxed Claude preview reports `Possible Claude sandbox placeholders`, follow
   the check below. For any other failure or ambiguity, stop in place. Never
   force removal, change Git tracking or stop unrelated services. If the developer
   changes the scope, preview again with the chosen options. On a preview-only request,
   stop after reporting the result without leaving the worktree.

## Claude Code sandbox placeholders

Claude can keep the target writable after `ExitWorktree`, so placeholders can recur
during the preview from the original directory. Treat the initial preview and the
post-return preview separately. **Each** can have one retry with fresh approval, only
when that sandboxed preview reports the placeholder message. Never ignore, delete,
stash or stage suspect files.

1. Stay in the current session directory. Show the suspect paths and ask to repeat
   this exact `--dry-run` once outside Claude's sandbox. Approval covers that preview
   alone. Never reuse a previous approval or combine preview and execution.
2. Wait for sandboxed commands targeting the checkout to finish. With the developer's
   approval and the host's per-command permission, repeat the preview using the same
   trusted helper, absolute paths, live `--session-dir` and flags. Never change sandbox
   settings, exclusions or Git ignore rules.
3. Require a successful full preview, the same repository, checkout, branch, index,
   state path and size, and disappearance of the suspect entries. If permission is
   denied or unavailable, a path persists, a check fails or anything is uncertain,
   stop and report it. Do not repeat a failed unsandboxed preview.

On a preview-only request, stop here. For a requested removal, continue in the same
session. A clean preview inside the target never authorises execution.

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

The session, command and trusted helper must all be outside the checkout and its
state for the final preview. After returning, repeat it in a fresh shell with the new live
`--session-dir` and the same absolute paths and options. If placeholders recur, apply
the [Claude check](#claude-code-sandbox-placeholders) again with fresh permission.
If already outside, use the preview just performed there. Verify the same repository,
branch, checkout, index, state and retention flags. Stop on any mismatch or new blocker.

In Codex, if this chat attached the target, use `list_attachments` and `remove_attachment`
when available to unlink only the exact worktree path immediately before execution.
Unlinking leaves the checkout on disk. Verify the live directory is still outside. If
cleanup fails and the same checkout is still registered and intact, restore that link.

Only for a requested removal, replace `--dry-run` with `--execute` in the final reviewed
command. Keep all other arguments unchanged.

Use normal permissions unless **Claude's final preview required the placeholder retry
and passed outside the sandbox**. In that case a sandboxed command can recreate the
same files. Follow these steps before execution.

1. Show the exact command, checkout, branch, state path and size, and what will be
   deleted or kept. Ask the developer for **separate, explicit approval** to run that
   one `--execute` outside the sandbox. Neither the removal request nor preview approval
   grants this permission.
2. Only with that approval and the host's per-command permission, verify the live
   directory is unchanged and run the trusted helper once outside the sandbox. Avoid
   concurrent sandboxed commands targeting the checkout. Otherwise stop and leave
   everything in place.

The helper rechecks the target and uses Git's safe worktree and local branch deletion
before removing verified state, subject to the retention flags. Never retry a failed
`--execute`, force removal or run a separate recursive delete. Report any partial result.

Report what was removed or kept, the remaining checkouts and state directories, and the
session's current directory. Continue in that session without the removed worktree's
environment. Removing the checkout releases its index. Leave remote branches and personal
settings alone.

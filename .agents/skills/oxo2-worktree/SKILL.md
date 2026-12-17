---
name: oxo2-worktree
description: Create and enter a new OxO2 Git worktree with its own branch, ports, test data directories and shell environment. Use for /oxo2-worktree NAME or a request to start OxO2 work in a new checkout.
---

# Create an OxO2 worktree

Provision only. Leave builds, dataloads, services, pushes and removal to separate requests.

1. Get the feature name from the request. Ask if missing. Use the exact name for the branch
   and state directory, and by default the checkout directory. If invalid or taken, report it.
   Before switching directories, note the host session's working directory and the absolute
   path to the sibling [removal skill](../oxo2-worktree-remove/SKILL.md) in this installation.
2. Run the bundled [create_worktree.py](scripts/create_worktree.py) using Python 3.10+ and Git.
   Resolve the script relative to this skill. Run from the developer's checkout or workspace.
   Quote each user argument separately. From the repository root the command is

   ```sh
   python3 .agents/skills/oxo2-worktree/scripts/create_worktree.py NAME
   ```

   On native Windows use `py -3` or `python`. The helper discovers the main checkout even when
   invoked inside a linked worktree. It also recognises one OxO2 clone directly under the
   current directory. If ambiguous, ask which checkout to use and supply `--repo PATH`.

   | Option | When to use it |
   | --- | --- |
   | `--workspace DIR` | Override the main checkout's parent for `worktrees/NAME` and `worktree-state/NAME`. |
   | `--path DIR` | A host or user requires a specific full checkout path. State remains under the workspace. |
   | `--base REMOTE/BRANCH` | Use a base other than `origin/dev`, for example `upstream/dev`. |
   | `--offline` | Use a cached remote ref or a local branch, e.g. `--offline --base dev`. |
   | `--direnv` | The developer opted into creating and authorising a generated `.envrc`. |
   | `--dry-run` | Preview paths and available ports. Stop after reporting the preview. |

3. Let the helper fetch, add the linked worktree and assign its environment. Respect the
   developer's sandbox and workspace instructions. Request only missing access for the
   operation. Never force an existing checkout, silently fall back to a stale ref or delete
   partial work. On failure, report what was created and the specific error.
4. Use the reported checkout path. Preserve existing project instructions and settings.
   Only use a developer's shared settings helper when their trusted local instructions call
   for it and the checkout is within its supported workspace. Skip personal configuration
   otherwise. Never copy another developer's permissions or change global settings.
5. Verify the branch and clean status with `git -C PATH status --short --branch`. Load the
   generated environment from the new checkout in a child shell. Use
   `source .oxo2/activate.sh` in Bash, `. .\.oxo2\activate.ps1` in PowerShell, or
   `direnv exec . COMMAND` when enabled. Check the reported index, ports, state directories
   and test config. Load the environment again for later commands in fresh shells.
6. Keep the original session available for cleanup. Remember the reported source checkout,
   main checkout, workspace, base, absolute checkout and state paths in this conversation.
   The helper's starting directory can differ from the session's directory. Use the original
   removal skill later even if the new branch lacks it.

   - **Codex:** Keep the chat rooted at the starting directory. Attach the registered
     checkout when supported or required by the host. Verify the live chat directory after
     attachment. Scope edits to the absolute checkout path and use the command's working
     directory or `git -C` for work there. Avoid Git Handoff, which can move the branch.
   - **Claude Code:** If both worktree tools are available, call `EnterWorktree` with
     `path` set to the registered checkout. Remember whether entry succeeded so cleanup
     can use `ExitWorktree` with `action: "keep"`. If either tool is unavailable or entry
     fails, keep the session at its starting directory and scope commands to the checkout
     as above.

Report the branch, checkout, index, four ports, state directory and `OXO2_CONFIG` from the
actual output. Include the return directory and how the checkout is being used. Mention any
skipped integration. A preview does not reserve ports.

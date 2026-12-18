"""Preview or remove a provisioned OxO2 checkout, its local branch and private state."""

import argparse
import os
import shlex
import shutil
import stat
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "oxo2-worktree" / "scripts"))
from environment import MAX_INDEX, available, ports
from worktree import allocation_lock, discover, git, registrations, validate_name

# Only used to explain a failed preview. Every untracked path still blocks removal.
CLAUDE_SANDBOX_PATHS = {
    ".bash_profile",
    ".bashrc",
    ".gitconfig",
    ".gitmodules",
    ".idea",
    ".mcp.json",
    ".profile",
    ".ripgreprc",
    ".vscode",
    ".zprofile",
    ".zshrc",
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
}


def possible_claude_placeholders(checkout: Path, changes: list[str]) -> bool:
    """Claude's sandbox can expose empty stubs or /dev/null mounts during a command."""
    for entry in changes:
        if not entry.startswith("?? ") or entry[3:] not in CLAUDE_SANDBOX_PATHS:
            return False
        info = (checkout / entry[3:]).lstat()
        if stat.S_ISREG(info.st_mode) and info.st_size == 0:
            continue
        if stat.S_ISCHR(info.st_mode) and info.st_rdev == os.stat(os.devnull).st_rdev:
            continue
        return False
    return bool(changes)


def check_target(main: Path, checkout: Path, state: Path, name: str):
    trees = registrations(main)
    if checkout == main or checkout not in trees:
        raise ValueError(f"Expected a registered linked worktree of {main}: {checkout}")
    record = trees[checkout]
    if "locked" in record or "prunable" in record:
        raise ValueError(f"Worktree is locked or stale: {checkout}")
    if record.get("branch") != f"refs/heads/{name}":
        raise ValueError(f"Worktree must be on branch {name}: {checkout}")

    for path in (checkout, state):
        if path.resolve() != path or path.is_symlink() or os.path.ismount(path):
            raise ValueError(f"Refusing a redirected path or mount: {path}")
        if any(tree.is_relative_to(path) for tree in trees if tree != checkout):
            raise ValueError(f"Another registered checkout is inside {path}.")
    if any(state.is_relative_to(tree) for tree in trees) or checkout.is_relative_to(state):
        raise ValueError("The state directory overlaps a checkout.")

    # A registered path might now contain another clone or point to another Git directory.
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    if (
        not (checkout / ".git").is_file()
        or Path(git(checkout, "rev-parse", "--show-toplevel")) != checkout
        or git(checkout, *common) != git(main, *common)
        or git(checkout, "branch", "--show-current") != name
    ):
        raise ValueError(f"Checkout does not match its Git registration: {checkout}")


def return_required(checkout: Path, state: Path, session_dir: Path | None) -> bool:
    # An agent can run a command outside its own working directory. Check both and the
    # helper itself so that no host override can permit deleting the active checkout.
    locations = [Path.cwd().resolve(), Path(__file__).resolve()]
    if session_dir is not None:
        if not session_dir.is_absolute():
            raise ValueError("--session-dir must be the absolute path of the live session.")
        session = session_dir.resolve(strict=True)
        if not session.is_dir():
            raise ValueError(f"Expected a session directory: {session}")
        locations.append(session)
    return any(path.is_relative_to(root) for path in locations for root in (checkout, state))


def verify_environment(checkout: Path, state: Path, default_checkout: Path) -> int:
    marker = checkout / ".worktree-index"
    if marker.is_symlink() or not marker.is_file():
        raise ValueError(f"Missing or unsafe worktree index: {marker}")
    value = marker.read_text(encoding="ascii").strip()
    if not value.isdecimal() or not 1 <= int(value) <= MAX_INDEX:
        raise ValueError(f"Invalid worktree index: {marker}")

    # Derive deletion paths independently. Never execute activation files or follow paths
    # supplied by the checkout. The generated exports also identify custom --path layouts.
    activation = checkout / ".oxo2" / "activate.sh"
    if activation.is_file() and activation.resolve() == activation:
        exports = activation.read_text(encoding="utf-8").splitlines()
        for key, expected in (
            ("WORKTREE_INDEX", value),
            ("OXO2_DATA", state / "data"),
            ("OXO2_CONFIG", checkout / "oxo-config-test.json"),
        ):
            if f"export {key}={shlex.quote(str(expected))}" not in exports:
                raise ValueError(
                    f"{key} does not match {activation}. Check --workspace and --path."
                )
    elif (
        checkout != default_checkout
        or activation.parent.exists()
        or not (checkout / ".envrc").is_file()
    ):
        raise ValueError(f"Cannot verify the OxO2 environment at {checkout}.")
    return int(value)


def state_size(directory: Path) -> int:
    """Count bytes without traversing links, mounted filesystems or nested repositories."""
    size = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if entry.name.casefold() == ".git":
                raise ValueError(f"Refusing to remove a nested Git repository: {entry.path}")
            if stat.S_ISLNK(info.st_mode):
                continue
            if stat.S_ISDIR(info.st_mode):
                child = Path(entry.path)
                if os.path.ismount(child) or child.resolve() != child:
                    raise ValueError(f"Unexpected mount or junction in state: {child}")
                size += state_size(child)
            else:
                size += info.st_size
    return size


def branch_checks(main: Path, checkout: Path, args) -> list[str]:
    # A pushed topic branch may track itself on the remote. Check integration separately
    # from the additional upstream/HEAD safety check made by git branch -d.
    refs = git(
        main, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes"
    ).splitlines()
    choices = (
        [f"refs/remotes/{args.base}", f"refs/heads/{args.base}"]
        if args.base
        else ["refs/remotes/origin/dev", "refs/heads/dev"]
    )
    branch = f"refs/heads/{args.name}"
    base = next((ref for ref in choices if ref in refs and ref != branch), None)
    if not base:
        raise ValueError(
            f"Cannot resolve {args.base or 'origin/dev or dev'} locally. Specify --base."
        )
    commits = git(checkout, "log", "--oneline", f"{base}..HEAD")
    print(f"Commits outside {base}:\n{commits or '(none)'}")
    if args.keep_branch:
        return []
    if commits:
        return ["The branch has unmerged commits. Merge them or use --keep-branch."]

    # Predict a refusal by git branch -d before removing the checkout. Still use -d afterwards.
    upstream = git(main, "for-each-ref", "--format=%(upstream)", branch)
    safety_ref = upstream if upstream in refs else "HEAD"
    if safety_ref != base and not git(main, "branch", "--merged", safety_ref, "--list", args.name):
        return [
            f"Git cannot safely delete {args.name} relative to {safety_ref}. Use --keep-branch."
        ]
    return []


def inspect(main: Path, checkout: Path, state: Path, index: int, args):
    print(f"Checkout: {checkout}\nLocal branch: {args.name}\nWorktree index: {index}")
    snapshot = state.stat() if state.exists() else None
    if snapshot:
        if not stat.S_ISDIR(snapshot.st_mode):
            raise ValueError(f"State is not a directory: {state}")
        size = state_size(state)
        print(f"State: {state} ({size:,} bytes, {size / 1024**2:.2f} MiB)")
    else:
        print(f"State already absent: {state}")

    status = git(
        checkout,
        "status",
        "--porcelain",
        # Expand untracked directories in previews so .claude/ cannot hide real files.
        "--untracked-files=normal" if args.execute else "--untracked-files=all",
        "--ignore-submodules=none",
        "--ignored=matching",
    )
    if status:
        print("Checkout files (!! marks ignored files that Git will also remove):")
        print(status)
    changes = [line for line in status.splitlines() if not line.startswith("!! ")]
    blockers = branch_checks(main, checkout, args)

    busy = [port for port in ports(index).values() if not available(port)]
    if busy:
        blockers.append(
            f"Ports unavailable: {busy}. Check for running services or retry after a recent shutdown."
        )
    if changes:
        if not args.execute and not blockers and possible_claude_placeholders(checkout, changes):
            blockers.append(
                "Possible Claude sandbox placeholders. If this preview was sandboxed, "
                "request fresh approval to repeat this --dry-run once outside the sandbox. "
                "That approval covers this preview alone. Do not delete or ignore these files."
            )
        else:
            blockers.append("Commit, stash or move the changes and untracked files first.")
    if blockers:
        raise ValueError("Removal blocked. " + " ".join(blockers))

    print("Branch:", "keep" if args.keep_branch else "delete with git branch -d")
    if snapshot:
        print("State:", "keep" if args.keep_state else "delete")
    return snapshot


def remove(args):
    main = next(iter(registrations(discover(args.repo))))
    if not args.name:
        print(git(main, "worktree", "list"))
        if args.execute:
            raise ValueError("A worktree name is required for removal.")
        return
    validate_name(main, args.name)
    workspace = (args.workspace or main.parent).resolve()
    default_checkout = workspace / "worktrees" / args.name
    checkout = Path(os.path.abspath(args.path)) if args.path else default_checkout
    state = workspace / "worktree-state" / args.name

    with allocation_lock(main) if args.execute else nullcontext():
        check_target(main, checkout, state, args.name)
        must_return = return_required(checkout, state, args.session_dir)
        if must_return and args.execute:
            raise ValueError(
                "Leave the target checkout and state directory first. "
                f"Run an outside copy of the helper from the original workspace or {main}."
            )
        print(f"Main checkout: {main}")
        index = verify_environment(checkout, state, default_checkout)
        snapshot = inspect(main, checkout, state, index, args)
        if not args.execute:
            if must_return:
                print(
                    "Preview only. Return to the original workspace and repeat the preview "
                    "with an outside copy of the helper before removal."
                )
            else:
                print("Preview only. Re-run with --execute to remove.")
            return

        # Stop at the first failure. In particular, keep state if Git refuses either step.
        sys.stdout.flush()
        git(main, "worktree", "remove", str(checkout))
        print(f"Removed {checkout}. Released worktree index {index}.")
        if not args.keep_branch:
            git(main, "branch", "-d", "--", args.name)
            print(f"Deleted local branch {args.name}.")
        if snapshot and not args.keep_state:
            if state.resolve() != state or not os.path.samestat(snapshot, state.lstat()):
                raise ValueError(f"State changed during removal. Preserved {state}.")
            shutil.rmtree(state)
            print(f"Removed {state}.")

    print("Remaining worktrees:")
    print(git(main, "worktree", "list"))
    print(f"Remaining state under {state.parent}:")
    if state.parent.is_dir():
        for child in sorted(state.parent.iterdir()):
            print(child.name)


def main():
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    os.environ.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("name", nargs="?", help="Worktree branch name (omit to list checkouts)")
    parser.add_argument("--repo", type=Path, help="Select an OxO2 checkout")
    parser.add_argument(
        "--session-dir",
        type=Path,
        help="Absolute path of the agent's live working directory when commands run elsewhere",
    )
    parser.add_argument("--workspace", type=Path, help="Workspace used for creation")
    parser.add_argument("--path", type=Path, help="Exact checkout path used for creation")
    parser.add_argument(
        "--base", help="Local or cached integration branch (default origin/dev or dev)"
    )
    parser.add_argument("--keep-branch", action="store_true", help="Preserve the local branch")
    parser.add_argument("--keep-state", action="store_true", help="Preserve the state directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Inspect only (default)")
    mode.add_argument("--execute", action="store_true", help="Perform the reviewed removal")
    try:
        remove(parser.parse_args())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"oxo2-worktree-remove: {error}\n")


if __name__ == "__main__":
    main()

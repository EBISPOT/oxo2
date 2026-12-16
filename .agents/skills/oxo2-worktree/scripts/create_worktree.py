"""Provision a linked OxO2 checkout without building or starting any services."""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path

sys.dont_write_bytecode = True  # Keep --dry-run read-only even on first use.
from environment import environment, free_index, write_environment


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], stdout=subprocess.PIPE, check=True, encoding="utf-8"
    )
    return result.stdout.rstrip("\n")


def looks_like_oxo2(path: Path) -> bool:
    return (path / "oxo-config-test.json").is_file() and (path / "oxo2-backend").is_dir()


def discover(repo: Path | None) -> Path:
    start = (repo or Path.cwd()).resolve(strict=True)
    for parent in (start, *start.parents):
        if (parent / ".git").exists() and looks_like_oxo2(parent):
            return parent
    if repo is None:
        # Also support invocation from a workspace containing a single OxO2 clone.
        matches = [
            child
            for child in start.iterdir()
            if (child / ".git").exists() and looks_like_oxo2(child)
        ]
        if len(matches) == 1:
            return matches[0].resolve()
    raise ValueError("Cannot identify one OxO2 checkout. Specify --repo PATH.")


def worktrees(repo: Path) -> list[Path]:
    records = git(repo, "worktree", "list", "--porcelain", "-z").split("\0")
    return [
        Path(item.removeprefix("worktree ")) for item in records if item.startswith("worktree ")
    ]


def validate_name(repo: Path, name: str):
    # A single component for Git, the checkout directory and the state directory on every OS.
    if (
        not name
        or name.startswith("-")
        or name.endswith((".", " "))
        or name.upper() == "HEAD"
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]", name.split(".")[0], re.IGNORECASE)
    ):
        raise ValueError(f"Invalid portable worktree name: {name!r}")
    git(repo, "check-ref-format", f"refs/heads/{name}")


def check_destinations(main: Path, checkouts: list[Path], name: str, checkout: Path, state: Path):
    if git(main, "branch", "--list", name):
        raise ValueError(f"Branch already exists: {name}")
    for path in (checkout, state):
        if path.name == ".." or path.exists() or path.is_symlink():
            raise ValueError(f"Destination already exists: {path}")
        if any(path.is_relative_to(tree) or tree.is_relative_to(path) for tree in checkouts):
            raise ValueError(f"Destination overlaps a registered worktree: {path}")
        parent = next((directory for directory in path.parents if directory.exists()), None)
        if parent is None or not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
            raise ValueError(f"Cannot create {path}. Check the parent directory and permissions.")
    if checkout.is_relative_to(state) or state.is_relative_to(checkout):
        raise ValueError("Checkout and state paths must be separate.")


def base_ref(main: Path, base: str, offline: bool, dry_run: bool) -> str:
    git(main, "check-ref-format", f"refs/heads/{base}")
    remote, _, branch = base.partition("/")
    if branch and not remote.startswith("-") and remote in git(main, "remote").splitlines():
        ref = f"refs/remotes/{base}"
        if not offline and not dry_run:
            git(
                main,
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                remote,
                f"refs/heads/{branch}:{ref}",
            )
        if not offline and dry_run:
            print(f"Would fetch {branch} from {remote}. Base contents will be checked after fetch.")
            return ref
    elif offline:
        ref = f"refs/heads/{base}"
    else:
        raise ValueError(
            f"Expected a configured remote/branch for --base, got {base!r}. "
            "Use --offline for a local branch."
        )

    # Check the base before creating a branch. Never replace tracked setup files.
    entries = git(
        main, "ls-tree", ref, "--", "oxo-config-test.json", ".envrc", ".worktree-index", ".oxo2"
    ).splitlines()
    if len(entries) != 1 or not re.fullmatch(
        r"100[0-7]{3} blob \w+\toxo-config-test.json", entries[0]
    ):
        raise ValueError(
            f"{base} needs a regular oxo-config-test.json and must leave "
            ".envrc, .worktree-index and .oxo2 untracked."
        )
    return ref


@contextmanager
def allocation_lock(main: Path):
    # Serialize Git registration and index assignment across all workspaces of this clone.
    common = Path(git(main, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    lock = common / "oxo2-worktree.lock"
    deadline = time.monotonic() + 30
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise ValueError(f"Timed out waiting for another provisioner: {lock}") from None
            time.sleep(0.1)
    try:
        yield
    finally:
        lock.rmdir()


def add_worktree(main: Path, name: str, ref: str, checkout: Path, state: Path):
    # Git can create the branch before discovering that a destination is unwritable.
    checkout.mkdir(parents=True)
    try:
        state.mkdir(parents=True)
    except OSError:
        checkout.rmdir()
        raise
    try:
        git(main, "worktree", "add", "-b", name, str(checkout), ref)
    except subprocess.CalledProcessError:
        # Release only empty reservations. Preserve any Git metadata and partial checkout.
        for path in (state, checkout):
            with suppress(OSError):
                path.rmdir()
        raise


def provision(args):
    if args.offline or args.dry_run:
        # Partial clones can otherwise fetch objects implicitly even during inspection.
        os.environ["GIT_NO_LAZY_FETCH"] = "1"
        os.environ["GIT_ALLOW_PROTOCOL"] = ""
    repo = discover(args.repo)
    validate_name(repo, args.name)
    main = worktrees(repo)[0]
    workspace = (args.workspace or main.parent).resolve()
    destination = args.path or workspace / "worktrees" / args.name
    checkout = destination.parent.resolve() / destination.name
    state = (workspace / "worktree-state").resolve() / args.name
    if args.direnv and not shutil.which("direnv"):
        raise ValueError("--direnv requires direnv on PATH. Omit it for manual activation.")

    with nullcontext() if args.dry_run else allocation_lock(main):
        checkouts = worktrees(main)
        check_destinations(main, checkouts, args.name, checkout, state)
        ref = base_ref(main, args.base, args.offline, args.dry_run)
        values = environment(checkout, state, free_index(checkouts))
        if args.dry_run:
            print("Dry run only. The proposed index and ports are not reserved.")
        else:
            add_worktree(main, args.name, ref, checkout, state)
            try:
                write_environment(checkout, state, values, args.direnv)
            except OSError:
                print(
                    f"Setup incomplete. Preserved branch {args.name}, checkout {checkout} "
                    f"and any files under {state}.",
                    file=sys.stderr,
                )
                raise

    print(f"Branch: {args.name} (from {args.base})\nCheckout: {checkout}\nState: {state}")
    for key, value in values.items():
        print(f"{key}={value}")
    if args.direnv:
        if args.dry_run:
            print("Would create and authorize .envrc with direnv allow.")
        else:
            subprocess.run(["direnv", "allow", str(checkout)], check=True)


def main():
    # Agents capture stdout through a pipe, which can default to a legacy Windows encoding.
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="New branch and directory name, without slashes")
    parser.add_argument("--repo", type=Path, help="OxO2 checkout (auto-detected by default)")
    parser.add_argument("--workspace", type=Path, help="Parent for worktrees/ and worktree-state/")
    parser.add_argument("--path", type=Path, help="Override the checkout path for a managed host")
    parser.add_argument("--base", default="origin/dev", help="Remote/branch (default: origin/dev)")
    parser.add_argument("--offline", action="store_true", help="Use a cached ref or local branch")
    parser.add_argument("--direnv", action="store_true", help="Create and authorize a local .envrc")
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview without fetching or writing"
    )
    try:
        provision(parser.parse_args())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"oxo2-worktree: {error}\n")


if __name__ == "__main__":
    main()

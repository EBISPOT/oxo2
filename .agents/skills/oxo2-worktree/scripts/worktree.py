"""Local Git discovery, naming and coordination shared by the two OxO2 skills."""

import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path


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


def registrations(repo: Path) -> dict[Path, dict[str, str]]:
    """Git lists the main checkout first. NUL delimiters preserve unusual paths."""
    result = {}
    for record in git(repo, "worktree", "list", "--porcelain", "-z").split("\0\0"):
        if not record:
            continue
        fields = {}
        for line in record.split("\0"):
            key, _, value = line.partition(" ")
            fields[key] = value
        result[Path(fields.pop("worktree"))] = fields
    return result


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
                raise ValueError(
                    f"Timed out waiting for another worktree operation: {lock}"
                ) from None
            time.sleep(0.1)
    try:
        yield
    finally:
        lock.rmdir()

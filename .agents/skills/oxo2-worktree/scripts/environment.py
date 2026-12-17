"""Allocate one OxO2 test stack and render the same environment for both shells."""

import errno
import shlex
import socket
from pathlib import Path

# PowerShell recognises typographic apostrophes as single-quote delimiters too.
POWERSHELL_QUOTES = str.maketrans({quote: quote * 2 for quote in "'\u2018\u2019\u201a\u201b"})

# Leave room for Solr's JMX port at +10000.
MAX_INDEX = (65535 - 10000 - 20000 - 84) // 100

DIRECTORIES = {
    "OXO2_DATA": "data",
    "OXO2_DATA_TEST": "test-data",
    "SOLR_HOME": "solr-data",
    "SOLR_HOME_TEST": "test-solr-data",
    "NEXTFLOW_DIR": "nextflow",
    "SOLR_LOGS_DIR": "solr-logs",
}


def ports(index: int) -> dict[str, int]:
    base = 20000 + index * 100
    return {
        "OXO_FRONTEND_PORT": base,
        "OXO2_BACKEND_PORT": base + 10,
        "SOLR_PORT": base + 83,
        "SOLR_PORT_TEST": base + 84,
    }


def available(port: int) -> bool:
    # Probe only. No listener or reservation survives provisioning.
    for family, host in [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")]:
        try:
            with socket.socket(family) as probe:
                probe.bind((host, port))
        except OSError as error:
            if family == socket.AF_INET6 and error.errno in (
                errno.EAFNOSUPPORT,
                errno.EADDRNOTAVAIL,
            ):
                continue
            # Windows reports WSAEADDRINUSE for busy ports and WSAEACCES for excluded ranges.
            if error.errno == errno.EADDRINUSE or getattr(error, "winerror", None) in (
                10048,
                10013,
            ):
                return False
            raise
    return True


def free_index(checkouts: list[Path]) -> int:
    taken = set()
    for checkout in checkouts:
        path = checkout / ".worktree-index"
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink at {path}")
        try:
            value = path.read_text(encoding="ascii").strip()
        except FileNotFoundError:
            continue
        if not value.isdecimal():
            raise ValueError(f"Invalid worktree index in {path}")
        taken.add(int(value))

    for index in range(1, MAX_INDEX + 1):
        if index not in taken and all(available(port) for port in ports(index).values()):
            return index
    raise ValueError("No free OxO2 port block found.")


def environment(checkout: Path, state: Path, index: int) -> dict[str, str]:
    assigned = ports(index)
    solr = f"http://localhost:{assigned['SOLR_PORT']}/solr"
    return {
        "WORKTREE_INDEX": str(index),
        **{key: str(value) for key, value in assigned.items()},
        **{key: str(state / name) for key, name in DIRECTORIES.items()},
        "OXO2_CONFIG": str(checkout / "oxo-config-test.json"),
        "OXO2_SOLR_HOST": solr,
        "SOLR_URL": solr,
        "OXO2_SOLR_HOST_TEST": f"http://localhost:{assigned['SOLR_PORT_TEST']}/solr",
        "OXO_BACKEND_URL": f"http://localhost:{assigned['OXO2_BACKEND_PORT']}",
        "OXO_PUBLIC_URL": "/",
    }


def write_environment(checkout: Path, state: Path, values: dict[str, str], direnv: bool):
    for directory in DIRECTORIES.values():
        (state / directory).mkdir()

    activation = checkout / ".oxo2"
    activation.mkdir()
    # Keep worktrees clean even on bases predating the repository's /.oxo2/ ignore rule.
    (activation / ".gitignore").write_text("*\n", encoding="ascii")
    with (checkout / ".worktree-index").open("x", encoding="ascii", newline="\n") as output:
        output.write(values["WORKTREE_INDEX"] + "\n")

    bash = "".join(f"export {key}={shlex.quote(value)}\n" for key, value in values.items())
    (activation / "activate.sh").write_text(bash, encoding="utf-8", newline="\n")
    # Windows PowerShell 5.1 needs a BOM for UTF-8. Single quotes suppress interpolation.
    with (activation / "activate.ps1").open("x", encoding="utf-8-sig") as output:
        for key, value in values.items():
            literal = value.translate(POWERSHELL_QUOTES)
            output.write(f"$env:{key} = '{literal}'\n")
    if direnv:
        # Authorize only literal assignments. Never source another, mutable file from .envrc.
        with (checkout / ".envrc").open("x", encoding="utf-8", newline="\n") as output:
            output.write(bash)

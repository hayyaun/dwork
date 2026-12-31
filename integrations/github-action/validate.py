"""Run only the pinned Dwork CLI's read-only validate command."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


MAX_PROJECTS = 128
MAX_INPUT = 16384
MAX_LOG = 8192
TIMEOUT = 120


def workspace_directories(root: Path, entries: str) -> list[Path]:
    """Select exact dwork.yml workspace directories, without parent fallback."""
    if len(entries) > MAX_INPUT:
        raise ValueError("Workspace directory list is too long.")
    names = [name.strip() for name in entries.split("\n") if name.strip()]
    if not 1 <= len(names) <= MAX_PROJECTS:
        raise ValueError(f"Specify 1 to {MAX_PROJECTS} workspace directories.")
    root = root.resolve(strict=True)
    paths = []
    for name in names:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("Workspace directories must be relative, without '..'.")
        if any(ord(c) < 32 or ord(c) == 127 for c in name):
            raise ValueError("Workspace directories cannot contain control characters.")
        try:
            directory = (root / path).resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as error:
            raise ValueError(f"Workspace directory does not exist: {name!r}") from error
        if not directory.is_relative_to(root) or not directory.is_dir():
            raise ValueError(f"Workspace directory is outside the checkout or is not a directory: {name!r}")
        config = directory / "dwork.yml"
        if config.is_symlink() or not config.is_file():
            raise ValueError(f"Expected a regular dwork.yml in {name!r} (no symlink).")
        if directory not in paths:
            paths.append(directory)
    return paths


def validator_environment(home: Path) -> dict[str, str]:
    """Use no job secrets, user Docker config, registry state, or live daemon."""
    home.mkdir()
    docker_config = home / ".docker"
    docker_config.mkdir()
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "DOCKER_CONFIG": str(docker_config),
        # Compose's local config command requires no Engine connection.
        "DOCKER_HOST": "unix://" + str(home / "no-daemon.sock"),
        "COMPOSE_DISABLE_ENV_FILE": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "NO_COLOR": "1",
        "LC_ALL": "C.UTF-8",
    }


def log_text(text: str) -> None:
    # Never forward untrusted YAML/path/Compose text as Actions workflow commands
    # or raw terminal control sequences.
    for line in text[:MAX_LOG].splitlines():
        safe = "".join(c if c.isprintable() else "?" for c in line)
        print("dwork | " + safe[:1000])
    if len(text) > MAX_LOG:
        print("dwork | (output truncated)")


def validate(root: Path, executable: Path, entries: str, *, diagnostics: bool = False) -> int:
    root = root.resolve(strict=True)
    directories = workspace_directories(root, entries)
    # Never use an executable from the project's checkout or its PATH.
    executable = executable.resolve(strict=True)
    if executable.is_relative_to(root):
        raise ValueError("The Dwork executable must not be part of the project checkout.")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="dwork-validate-") as temp:
        env = validator_environment(Path(temp) / "home")
        for directory in directories:
            log_text(f"Checking {str(directory.relative_to(root))!r}/dwork.yml")
            try:
                result = subprocess.run(
                    [str(executable), "validate"], cwd=directory, env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE if diagnostics else subprocess.DEVNULL,
                    stderr=subprocess.PIPE if diagnostics else subprocess.DEVNULL, text=True,
                    timeout=TIMEOUT, check=False, errors="replace",
                )
            except subprocess.TimeoutExpired:
                log_text("Validation timed out.")
                failures += 1
                continue
            if diagnostics:
                log_text(result.stdout or "")
                log_text(result.stderr or "")
            if result.returncode:
                log_text(f"Validation failed (exit {result.returncode}). Run dwork validate locally for details.")
                failures += 1
    print(f"Dwork validation: {len(directories) - failures}/{len(directories)} passed.")
    return int(bool(failures))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--dwork", required=True, type=Path)
    args = parser.parse_args()
    try:
        diagnostics = os.environ.get("DWORK_DIAGNOSTICS", "false")
        if diagnostics not in ("true", "false"):
            raise ValueError("diagnostics must be true or false.")
        return validate(
            args.workspace, args.dwork, os.environ.get("DWORK_DIRECTORIES", "."),
            diagnostics=diagnostics == "true",
        )
    except (OSError, ValueError, RuntimeError) as error:
        log_text(str(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())

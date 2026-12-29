"""Shared errors, workspace models, terminal choices, and console helpers."""

from dataclasses import dataclass, field
from pathlib import Path
import os
import json
import stat
import tempfile
import time
import uuid
import re
import sys
import zlib
from typing import TextIO


LINUX_TERMINALS = ("gnome-terminal", "konsole", "xfce4-terminal", "kitty", "xterm")
LAUNCHERS = ("auto", "windows-terminal", "apple-terminal", *LINUX_TERMINALS)


class DworkError(Exception):
    pass


def validate_workspace_name(name: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise DworkError(
            "Workspace name must contain letters, digits, dots, underscores, or hyphens"
            + " and start with a letter or digit."
        )


def color(value: object, style: str, stream: TextIO | None = None) -> str:
    """Keep pipes/logs plain; color is presentation only, never stored in plans."""
    stream = sys.stdout if stream is None else stream
    text = str(value)
    if not stream.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return text
    codes = {"start": "32", "stop": "31", "warning": "33", "bold": "1", "dim": "2", "grey": "90"}
    return "\033[" + codes.get(style, style) + "m" + text + "\033[0m"


def colored_name(value: object, display: object | None = None, stream: TextIO | None = None) -> str:
    # Python's hash() is randomized between invocations; CRC32 keeps names stable.
    palette = ("36", "35", "34", "96", "95", "94")
    code = palette[zlib.crc32(str(value).encode("utf-8")) % len(palette)]
    return color(value if display is None else display, code, stream)


# Optional local frontend consent channel. Remove it from the exported
# environment so a launched development task never inherits the session.
_FRONTEND_DIR = os.environ.pop("DWORK_FRONTEND_DIR", None)


def _atomic_json(path: Path, payload: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        json.dump(payload, handle)
        temporary = handle.name
    os.replace(temporary, path)


def _frontend_confirm(prompt: str, directory: str, *, timeout: float = 120) -> bool:
    root = Path(directory)
    try:
        info = root.lstat()
        if (
            not root.is_absolute()
            or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise DworkError("Frontend consent directory must be private and user-owned.")
    except OSError as error:
        raise DworkError("Frontend consent directory unavailable.") from error
    token = uuid.uuid4().hex
    request = root / "prompt.json"
    response = root / "reply.json"
    deadline = time.monotonic() + timeout
    payload = {"id": token, "prompt": prompt, "pending": True}
    _atomic_json(request, payload)
    print(prompt + " [waiting for frontend confirmation]", flush=True)
    try:
        while time.monotonic() < deadline:
            try:
                reply = json.loads(response.read_text())
                if reply.get("id") == token and type(reply.get("approve")) is bool:
                    return bool(reply["approve"])
            except (OSError, ValueError, AttributeError):
                pass
            time.sleep(0.1)
        print("Frontend confirmation expired; consent declined.", flush=True)
        return False
    finally:
        _atomic_json(request, {**payload, "pending": False})


def confirm_action(prompt: str) -> bool:
    if _FRONTEND_DIR is not None:
        return _frontend_confirm(prompt, _FRONTEND_DIR)
    try:
        return input(prompt + " (y/N) ").strip().lower() == "y"
    except EOFError:
        return False


@dataclass
class TerminalTask:
    title: str
    command: list[str]
    cwd: Path
    healthy: list[str] = field(default_factory=list)
    timeout: float = 180
    window: str = "new"
    launcher: str = "auto"
    confirm: bool = True
    workspace: str | None = None
    directory: str | None = None
    project: str | None = None


@dataclass
class BrowserTask:
    url: str
    wait_url: str | None = None
    timeout: float = 60
    confirm: bool = True
    browser: str = "default"


@dataclass(frozen=True)
class HostService:
    name: str
    driver: str
    unit: str
    cwd: str
    command: tuple[str, ...] = ()
    containers: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    health_url: str | None = None
    timeout: float = 180
    environment: tuple[tuple[str, str], ...] = ()


@dataclass
class Workspace:
    name: str
    directory: Path
    services: dict[str, object]
    enabled: bool = True
    selected: list[str] | None = None
    terminals: list[TerminalTask] = field(default_factory=list)
    configured: bool = False
    locked: bool = False
    browsers: list[BrowserTask] = field(default_factory=list)
    confirm: bool = True
    registration_name: str | None = None
    host_services: tuple[HostService, ...] = ()

    def manages(self, service: str) -> bool:
        return self.selected is None or service in self.selected

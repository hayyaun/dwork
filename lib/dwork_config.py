"""Resolve parsed configuration, Compose selection, and workspace discovery."""

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import os
import stat
import re
import xml.etree.ElementTree as ET
import sys

from dwork_common import BrowserTask, DworkError, TerminalTask, Workspace
from dwork_config_parse import (
    COMPOSE_ENV,
    WorkspaceConfig,
    decode_config,
    lock_value as lock_value,
    parse_config,
    parse_display_icon,
)
import dwork_docker


FILENAMES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
AGENT_MARKER = b"<!-- dwork:init -->"
AGENT_GUIDANCE = (
    b"## Development environment with dwork\n\n" + AGENT_MARKER + b"\n"
    b"- Use dwork to start this project's development environment. From the directory containing\n"
    b"  `dwork.yml`, review `dwork --dry-run`, then run `dwork` and respect its confirmation prompts.\n"
    b"  A switch can stop other registered workspaces. Review those stops with the user before\n"
    b"  proceeding.\n"
    b"- When the project structure or development workflow changes, update `dwork.yml` to match.\n"
    b"  Check Compose files and services, task commands and working directories, health checks,\n"
    b"  and browser URLs as applicable. Run `dwork validate` after editing it.\n"
)


def init_agent_guidance(path: Path, preview: bool) -> None:
    """Append local agent instructions without replacing or following an existing file."""
    try:
        flags = os.O_RDONLY if preview else os.O_RDWR | os.O_APPEND
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise DworkError("expected a regular file without links")
            fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            if preview:
                print("Would create " + str(path) + ":\n" + AGENT_GUIDANCE.decode(), end="")
            else:
                with path.open("xb") as stream:
                    stream.write(AGENT_GUIDANCE)
                print("Created " + str(path) + " with dwork guidance.")
            return

        with os.fdopen(fd, "rb" if preview else "r+b") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                raise DworkError("expected a regular file without links")
            content = stream.read()
            if b"\0" in content:
                raise DworkError("expected UTF-8 Markdown")
            content.decode("utf-8")
            if AGENT_MARKER in content.splitlines():
                print("Dwork guidance already present in " + str(path) + ".")
                return
            if preview:
                print("Would append to " + str(path) + ":\n" + AGENT_GUIDANCE.decode(), end="")
                return

            newline = b"\r\n" if b"\r\n" in content else b"\n"
            separator = b""
            if content and not content.endswith(newline * 2):
                separator = newline if content.endswith(b"\n") else newline * 2
            stream.write(separator + AGENT_GUIDANCE.replace(b"\n", newline))
        print("Added dwork guidance to " + str(path) + ".")
    except (DworkError, OSError, UnicodeError) as error:
        print(
            "Warning: Skipped dwork guidance in " + str(path) + ": " + str(error), file=sys.stderr
        )


def init_workspace(directory, preview=False):
    """Create a predictable local starter without inspecting or running workloads."""
    path = directory / "dwork.yml"
    if path.exists() or path.is_symlink():
        raise DworkError("dwork.yml already exists; edit it or run dwork validate.")
    enabled = any((directory / name).is_file() for name in FILENAMES)
    text = (
        "# yaml-language-server: $schema=https://raw.githubusercontent.com/hayyaun/dwork/main/schemas/dwork.schema.json\n"
        + "version: 1\ncompose:\n  enabled: "
        + ("true" if enabled else "false")
        + "\nterminals: []\nbrowsers: []\n"
    )
    if preview:
        print("Would create " + str(path) + ":\n" + text, end="")
        init_agent_guidance(directory / "AGENTS.md", preview=True)
        return 0
    # Exclusive creation also protects existing files and links if another process
    # creates the path after the check above.
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
    except FileExistsError:
        raise DworkError("dwork.yml already exists; edit it or run dwork validate.")
    init_agent_guidance(directory / "AGENTS.md", preview=False)
    print("Created " + str(path) + ". Review it, then run dwork validate.")
    return 0


def registration_directory(directory, options, discovered):
    # Preserve the invocation directory for relative CLI/environment file paths.
    if (
        options
        or os.environ.get("COMPOSE_FILE")
        or os.environ.get("COMPOSE_ENV_FILES")
        or discovered
    ):
        return directory
    ancestors = (directory, *directory.parents)
    for parent in ancestors:
        if (parent / "dwork.yml").is_file():
            return parent
    for parent in ancestors:
        if any((parent / f).is_file() for f in FILENAMES):
            return parent
    return directory


@contextmanager
def compose_environment(values):
    previous = {key: os.environ.get(key) for key in COMPOSE_ENV}
    try:
        for key in COMPOSE_ENV:
            os.environ.pop(key, None)
        os.environ.update(values)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def read_config(path):
    return decode_config(path.read_text())


MAX_ICON_BYTES = 1024 * 1024
SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_TAGS = {
    "svg",
    "g",
    "path",
    "rect",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
    "defs",
    "linearGradient",
    "radialGradient",
    "stop",
    "clipPath",
    "mask",
    "title",
    "desc",
    "symbol",
    "use",
    "pattern",
    "filter",
    "feBlend",
    "feColorMatrix",
    "feComposite",
    "feFlood",
    "feGaussianBlur",
    "feMerge",
    "feMergeNode",
    "feOffset",
}
SVG_LOCAL_URL = re.compile(r"url\(\s*['\"]?#[A-Za-z0-9_.:-]+['\"]?\s*\)", re.IGNORECASE)


def _safe_svg(data: bytes) -> bool:
    # The compositor receives a path, not an arbitrary document. Permit only
    # static, self-contained graphics, with no external resources or scripts.
    upper = data.upper()
    if any(token in upper for token in (b"<!DOCTYPE", b"<!ENTITY", b"<?XML-STYLESHEET")):
        return False
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError):
        return False
    if root.tag not in ("svg", SVG_NS + "svg"):
        return False
    for node in root.iter():
        if node.tag.removeprefix(SVG_NS) not in SVG_TAGS:
            return False
        for key, value in node.attrib.items():
            name = key.rsplit("}", 1)[-1].lower()
            if (
                name == "base"
                or name.startswith("on")
                or (name == "href" and not re.fullmatch(r"#[A-Za-z0-9_.:-]+", value))
            ):
                return False
            rest = SVG_LOCAL_URL.sub("", value).lower()
            if any(
                token in rest
                for token in (
                    "url(",
                    "@import",
                    "javascript:",
                    "data:",
                    "file:",
                    "http:",
                    "https:",
                    "\\",
                )
            ):
                return False
    return True


def _valid_icon(path: Path) -> bool:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or not 0 < metadata.st_size <= MAX_ICON_BYTES:
                return False
            data = stream.read(MAX_ICON_BYTES + 1)
    except OSError:
        return False
    if len(data) > MAX_ICON_BYTES:
        return False
    suffix = path.suffix.lower()
    if suffix == ".svg":
        return _safe_svg(data)
    if suffix == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if suffix == ".webp":
        return data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    return False


def workspace_display(directory: Path) -> dict[str, str] | None:
    """Best-effort read-only presentation data. Missing icons never block workloads."""
    try:
        root = directory.resolve(strict=True)
        config_path = (root / "dwork.yml").resolve(strict=True)
        if not config_path.is_relative_to(root) or not config_path.is_file():
            return None
        cfg = read_config(config_path)
        if type(cfg.get("version")) is not int or cfg["version"] != 1:
            return None
        icon = parse_display_icon(cfg)
        if icon is None:
            return None
        path = (root / icon).resolve(strict=True)
        if not path.is_relative_to(root) or not _valid_icon(path):
            return None
        return {"icon": str(path)}
    except (DworkError, OSError, RuntimeError, ValueError, TypeError):
        return None


def load_workspace(directory, options=(), *, compose_directory=None):
    path = directory / "dwork.yml"
    if not path.is_file():
        name, services = dwork_docker.read_model(directory, options)
        return Workspace(name, directory, services)
    return resolve_workspace(
        parse_config(read_config(path)), directory, options, compose_directory=compose_directory
    )


def resolve_workspace(
    config: WorkspaceConfig, directory: Path, options=(), *, compose_directory=None
):
    """Resolve external paths and Compose references after data-only validation."""
    enabled, files = config.enabled, config.files
    selected = None if config.selected is None else list(config.selected)
    if not enabled and (files or selected or options):
        raise DworkError(
            "compose.enabled is false; Compose files, services, and CLI options are not allowed."
        )
    if enabled:
        explicit_files = any(a in ("-f", "--file") or a.startswith("--file=") for a in options)
        file_options = (
            []
            if explicit_files or os.environ.get("COMPOSE_FILE")
            else [arg for file in files for arg in ("-f", str((directory / file).resolve()))]
        )
        name, services = dwork_docker.read_model(
            compose_directory or directory, [*file_options, *options]
        )
        if selected is not None and set(selected) - set(services):
            raise DworkError("compose.services contains an unknown service.")
    else:
        name, services = directory.name, {}
    terminals = []
    for task in config.terminals:
        title = task.title if task.title is not None else "dwork: " + name
        cwd = (directory / task.cwd).resolve()
        if not cwd.is_dir():
            raise DworkError("Terminal working directory does not exist: " + str(cwd))
        if task.healthy and (not enabled or set(task.healthy) - set(services)):
            raise DworkError(
                "Health prerequisites must name services in this workspace Compose model."
            )
        if selected is not None and set(task.healthy) - set(selected):
            raise DworkError("Health prerequisites must be included in compose.services.")
        for value in [title, str(cwd), *task.command]:
            if any(c in value for c in ("\0", "\r", "\n", ";")):
                raise DworkError(
                    "Terminal values cannot contain NUL, newlines, or Windows Terminal semicolon separators; use a script file."
                )
        terminals.append(
            TerminalTask(
                title,
                list(task.command),
                cwd,
                list(task.healthy),
                task.timeout,
                task.window,
                task.launcher,
                task.confirm,
            )
        )
    browsers = [
        BrowserTask(task.url, task.wait_url, task.timeout, task.confirm, task.browser)
        for task in config.browsers
    ]
    host_services = []
    for host in config.host_services:
        cwd = (directory / host.cwd).resolve()
        if not cwd.is_dir() or not cwd.is_relative_to(directory.resolve()):
            raise DworkError(
                "Host service cwd must be an existing directory inside the workspace: " + host.name
            )
        if host.containers and (not enabled or set(host.containers) - set(services)):
            raise DworkError(
                "Host service dependencies must name existing Compose services: " + host.name
            )
        if selected is not None and set(host.containers) - set(selected):
            raise DworkError(
                "Host service dependencies must be included in compose.services: " + host.name
            )
        host_services.append(replace(host, cwd=str(cwd)))
    return Workspace(
        name,
        directory,
        services,
        enabled,
        selected,
        terminals,
        True,
        config.locked,
        browsers,
        confirm=config.confirm,
        registration_name=config.name,
        host_services=tuple(host_services),
    )


def config_directory(directory, options):
    """Use explicit Compose directory/file selection as the config search origin."""
    for index, arg in enumerate(options):
        if arg == "--project-directory" and index + 1 < len(options):
            return (directory / options[index + 1]).resolve()
        if arg.startswith("--project-directory="):
            return (directory / arg.split("=", 1)[1]).resolve()
    for index, arg in enumerate(options):
        if arg in ("-f", "--file") and index + 1 < len(options) and options[index + 1] != "-":
            return (directory / options[index + 1]).resolve().parent
        if arg.startswith("--file=") and arg != "--file=-":
            return (directory / arg.split("=", 1)[1]).resolve().parent
    return directory


def discover(directory, options):
    origin = config_directory(directory, options)
    cfg_dir = next((p for p in (origin, *origin.parents) if (p / "dwork.yml").is_file()), None)
    if cfg_dir is not None:
        # YAML-owned paths use cfg_dir; explicit Compose selections retain the
        # caller's cwd, including when the configuration is found in a parent.
        explicit = options or os.environ.get("COMPOSE_FILE") or os.environ.get("COMPOSE_ENV_FILES")
        return [
            load_workspace(cfg_dir, options, compose_directory=directory if explicit else None)
        ], False
    try:
        return [load_workspace(directory, options)], False
    except DworkError:
        ancestors = (directory, *directory.parents)
        configured = (
            bool(options)
            or bool(os.environ.get("COMPOSE_FILE"))
            or bool(os.environ.get("COMPOSE_ENV_FILES"))
            or any((p / f).is_file() for p in ancestors for f in FILENAMES)
            or any((p / ".env").is_file() for p in ancestors)
        )
        if configured:
            raise
        children = [
            child
            for child in sorted(directory.iterdir())
            if child.name != ".git"
            and not child.is_symlink()
            and child.is_dir()
            and (
                (child / "dwork.yml").is_file()
                or any((child / file).is_file() for file in FILENAMES)
            )
        ]
        if not children:
            raise DworkError(
                "No dwork.yml or Compose config here, in parents, or in immediate subdirectories; nothing changed."
            )
        return [load_workspace(child) for child in children], True

#!/usr/bin/env python3
"""Plasma 6 KRunner D-Bus adapter. Dwork remains the lifecycle authority."""

import argparse
import asyncio
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

from dbus_next import Variant
from dbus_next.aio import MessageBus
from dbus_next.constants import RequestNameReply
from dbus_next.service import ServiceInterface, method

BUS = "io.github.hayyaun.dwork.KRunner"
OBJECT = "/runner"
INTERFACE = "org.kde.krunner1"
ICON = "io.github.hayyaun.dwork.KRunner"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
PREFIX = re.compile(r"^dwork(?:\s+|$)", re.IGNORECASE)
MAX_JSON = 4 * 1024 * 1024
TIMEOUT = 12
CACHE_SECONDS = 2
IDLE_SECONDS = 120
ACTIONS = {
    "open": ("Open workspace folder", "folder-open"),
    "up": ("Review start plan in Konsole", "media-playback-start"),
    "switch": ("Review switch plan in Konsole", "view-refresh"),
    "down": ("Review stop plan in Konsole", "media-playback-stop"),
}
STATUS = {
    "host_only": "Host only",
    "containers": "Containers",
    "directory_unavailable": "Directory unavailable",
    "docker_unavailable": "Docker unavailable",
    "different_target": "Different Docker target",
}


class RunnerError(Exception):
    """A safe, human-readable adapter error."""


def clean_env():
    """Never forward a frontend consent channel to an interactive operation."""
    env = dict(os.environ)
    env.pop("DWORK_FRONTEND_DIR", None)
    env.pop("XDG_ACTIVATION_TOKEN", None)
    paths = [p for p in env.get("PATH", "").split(os.pathsep) if os.path.isabs(p)]
    paths.extend([str(Path.home() / ".local/bin"), "/usr/local/bin", "/usr/bin", "/bin"])
    env["PATH"] = os.pathsep.join(dict.fromkeys(paths))
    return env


def executable(name, explicit=None):
    if explicit:
        if not os.path.isabs(explicit) or not os.path.isfile(explicit) or not os.access(explicit, os.X_OK):
            raise RunnerError(f"{name} executable must be an absolute executable file.")
        return explicit
    found = shutil.which(name, path=clean_env()["PATH"])
    if not found:
        raise RunnerError(f"{name} executable not found.")
    return found


def count(value):
    return type(value) is int and value >= 0


def bus_text(value):
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def pair(value, first, second):
    return isinstance(value, dict) and count(value.get(first)) and count(value.get(second))


@dataclass(frozen=True)
class Workspace:
    name: str
    path: str
    available: bool
    status: str
    protected: bool
    containers: tuple[int, int] | None
    tasks: tuple[int, int]
    host_active: int | None
    host_total: int | None
    host_unknown: int | None

    @property
    def id(self):
        # Never reconstruct a filesystem path or executable argument from a bus message.
        return hashlib.sha256((self.name + "\0" + self.path).encode()).hexdigest()

    def subtext(self):
        parts = [STATUS.get(self.status, self.status)]
        if self.containers is None:
            parts.append("containers unknown")
        else:
            parts.append(f"{self.containers[0]}/{self.containers[1]} containers")
        if self.host_total is not None:
            suffix = " (unknown states)" if self.host_unknown else ""
            parts.append(f"{self.host_active}/{self.host_total} host services{suffix}")
        parts.append(f"{self.tasks[0]} tasks")
        if self.tasks[1]:
            parts.append(f"{self.tasks[1]} unresolved")
        if self.protected:
            parts.append("protected")
        parts.append(self.path)
        return " · ".join(parts)

    def actions(self):
        return ["open", "up", "switch", "down"] if self.available else ["down"]


def parse_inventory(raw):
    try:
        snapshot = json.loads(raw)
        if (
            not isinstance(snapshot, dict) or type(snapshot.get("schema_version")) is not int
            or snapshot["schema_version"] != 1 or snapshot.get("scope") != "registered"
            or not isinstance(snapshot.get("docker"), dict)
            or not isinstance(snapshot.get("workspaces"), list)
        ):
            raise ValueError()
        result = []
        names, paths = set(), set()
        for row in snapshot["workspaces"]:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("name"), str) or not NAME.fullmatch(row["name"])
                or row["name"] in names or not bus_text(row.get("path"))
                or not os.path.isabs(row["path"]) or row["path"] in paths
                or type(row.get("directory_available")) is not bool
                or not bus_text(row.get("status"))
                or type(row.get("temporary_locked")) is not bool
                or not isinstance(row.get("members"), list)
                or not all(isinstance(m, dict) and type(m.get("protected")) is bool
                           and type(m.get("kept")) is bool for m in row["members"])
                or "containers" not in row
                or (row["containers"] is not None and not pair(row["containers"], "running", "total"))
                or not pair(row.get("tasks"), "running", "unresolved")
            ):
                raise ValueError()
            hosts = row.get("host_services")
            if "host_services" in row and (
                not isinstance(hosts, list) or not all(
                    isinstance(h, dict) and all(isinstance(h.get(key), str) and h[key]
                                              for key in ("name", "driver", "unit", "state"))
                    for h in hosts
                )
            ):
                raise ValueError()
            names.add(row["name"])
            paths.add(row["path"])
            containers = row["containers"]
            tasks = row["tasks"]
            known = {"active", "reloading", "activating", "deactivating", "inactive", "failed", "missing"}
            result.append(Workspace(
                row["name"], row["path"], row["directory_available"], row["status"],
                row["temporary_locked"] or any(m["protected"] or m["kept"] for m in row["members"]),
                None if containers is None else (containers["running"], containers["total"]),
                (tasks["running"], tasks["unresolved"]),
                None if hosts is None else sum(h["state"] == "active" for h in hosts),
                None if hosts is None else len(hosts),
                None if hosts is None else sum(h["state"] not in known for h in hosts),
            ))
        return result
    except (KeyError, TypeError, ValueError, UnicodeError, RecursionError) as error:
        raise RunnerError("Unsupported or invalid Dwork schema-v1 inventory.") from error


async def read_command(command, *arguments, limit=MAX_JSON):
    proc = await asyncio.create_subprocess_exec(
        command, *arguments, cwd=Path.home(), env=clean_env(),
        stdin=subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    async def collect():
        output = bytearray()
        while block := await proc.stdout.read(65536):
            output.extend(block)
            if len(output) > limit:
                raise RunnerError("Dwork response exceeds the size limit.")
        if await proc.wait() != 0:
            raise RunnerError("Dwork command failed. Run dwork list --json in a terminal.")
        return bytes(output)

    try:
        return await asyncio.wait_for(collect(), TIMEOUT)
    except BaseException as error:
        # Only the read-only query process group that we created. Kill the group
        # even if its leader exited but an inherited pipe is still held open.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.communicate(), 2)
        except asyncio.TimeoutError:
            # A descendant which detached from our query process group must not
            # block the launcher. The provider still returns the original error.
            pass
        if isinstance(error, asyncio.TimeoutError):
            raise RunnerError("Dwork inventory timed out.") from error
        raise


async def checked_dwork(explicit):
    command = executable("dwork", explicit)
    version = (await read_command(command, "--version", limit=1024)).decode(errors="replace").strip()
    found = re.fullmatch(r"dwork\s+(\d+)\.(\d+)\.(\d+)", version)
    if not found or tuple(map(int, found.groups())) < (0, 7, 0):
        raise RunnerError("Dwork 0.7.0 or newer is required.")
    return command


async def read_inventory(command):
    return parse_inventory(await read_command(command, "list", "--json"))


def matching_workspaces(rows, query):
    prefix = PREFIX.match(query)
    if not prefix:
        return []
    words = query[prefix.end():].casefold().split()
    return sorted(
        (w for w in rows if all(word in (w.name + " " + w.path).casefold() for word in words)),
        key=lambda w: (w.name.casefold(), w.path),
    )[:100]


def resolve_match(rows, match_id):
    if not re.fullmatch(r"[0-9a-f]{64}", match_id):
        raise RunnerError("Invalid workspace selection.")
    for row in rows:
        if row.id == match_id:
            return row
    raise RunnerError("Workspace registration changed. Search again.")


def lifecycle_args(action, workspace):
    if action not in ("up", "switch", "down") or not NAME.fullmatch(workspace.name):
        raise RunnerError("Invalid workspace action.")
    if action != "down" and (not workspace.available or not os.path.isdir(workspace.path)):
        raise RunnerError("Workspace directory unavailable.")
    return [action, workspace.name] + ([] if action == "down" else ["--confirm-plan"])


def launch(program, *args, activation_token=""):
    env = clean_env()
    if activation_token:
        env["XDG_ACTIVATION_TOKEN"] = activation_token
    return subprocess.Popen(
        [program, *args], cwd=Path.home(), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def notify_error(message):
    print(message, file=sys.stderr, flush=True)
    # A KRunner Run call is no-reply on Plasma. Show an error rather than silently ignoring it.
    try:
        launch(executable("notify-send"), "Dwork", message)
    except (RunnerError, OSError):
        pass


class Runner(ServiceInterface):
    def __init__(self, dwork=None):
        super().__init__(INTERFACE)
        self.dwork = dwork
        self.cached = []
        self.cache_time = float("-inf")
        self.cache_error = None
        self.lock = asyncio.Lock()
        self.last_request = time.monotonic()
        self.busy = 0
        self.token = ""
        self.token_time = float("-inf")

    async def snapshot(self, fresh=False):
        async with self.lock:
            if not fresh and time.monotonic() - self.cache_time < CACHE_SECONDS:
                if self.cache_error is not None:
                    raise RunnerError(self.cache_error)
                return self.cached
            try:
                command = await checked_dwork(self.dwork)
                self.cached = await read_inventory(command)
                self.cache_error = None
                return self.cached
            except (RunnerError, OSError) as error:
                # Coalesce failed queries as well; rapid typing must not queue
                # one slow inventory subprocess for every character.
                self.cached = []
                self.cache_error = str(error)
                raise
            finally:
                self.cache_time = time.monotonic()

    @method()
    def Actions(self) -> 'a(sss)':  # noqa: F722
        self.last_request = time.monotonic()
        return [[action, label, icon] for action, (label, icon) in ACTIONS.items()]

    @method()
    def SetActivationToken(self, token: 's'):  # noqa: F821
        if len(token) <= 4096 and "\0" not in token:
            self.token = token
            self.token_time = time.monotonic()

    @method()
    def Teardown(self):
        # Do not retain inventory beyond its short cache lifetime.
        self.cache_time = float("-inf")
        self.cached = []
        self.cache_error = None

    @method()
    async def Match(self, query: 's') -> 'a(sssida{sv})':  # noqa: F821,F722
        self.last_request = time.monotonic()
        if not PREFIX.match(query):
            return []
        self.busy += 1
        try:
            rows = matching_workspaces(await self.snapshot(), query)
            return [
                [w.id, w.name, ICON, 70, 1.0 if w.name.casefold() == query.strip()[5:].strip().casefold() else 0.8,
                 {"subtext": Variant("s", w.subtext()), "category": Variant("s", "Dwork workspaces"),
                  "actions": Variant("as", w.actions())}]
                for w in rows
            ]
        except (RunnerError, OSError) as error:
            return [["error", "Dwork unavailable", "dialog-warning", 50, 0.5,
                     {"subtext": Variant("s", str(error)), "actions": Variant("as", [])}]]
        finally:
            self.busy -= 1
            self.last_request = time.monotonic()

    @method()
    async def Run(self, match_id: 's', action_id: 's'):  # noqa: F821
        token = self.token if time.monotonic() - self.token_time < 10 else ""
        self.token = ""
        self.last_request = time.monotonic()
        action = action_id or "open"
        if action not in ACTIONS or not re.fullmatch(r"[0-9a-f]{64}", match_id):
            return
        self.busy += 1
        try:
            # Always re-read the registration. Match snapshots cannot authorize an operation.
            workspace = resolve_match(await self.snapshot(fresh=True), match_id)
            if action == "open":
                if not workspace.available or not os.path.isdir(workspace.path):
                    raise RunnerError("Workspace directory unavailable.")
                launch(executable("xdg-open"), workspace.path, activation_token=token)
            else:
                lifecycle_args(action, workspace)
                command = executable("dwork", self.dwork)
                # Konsole is only a foreground terminal handoff. No approval is transmitted,
                # and the helper will fail closed if the terminal is not interactive.
                launch(executable("konsole"), "--separate", "--hold", "-e", sys.executable,
                       str(Path(__file__).resolve()), "--dwork", command,
                       "--activate", action, match_id, activation_token=token)
        except (RunnerError, OSError) as error:
            notify_error(str(error))
        finally:
            self.busy -= 1
            self.last_request = time.monotonic()


async def serve(dwork):
    runner = Runner(dwork)
    bus = await MessageBus().connect()
    bus.export(OBJECT, runner)
    reply = await bus.request_name(BUS)
    if reply != RequestNameReply.PRIMARY_OWNER:
        bus.disconnect()
        raise RunnerError("Dwork KRunner service is already running.")
    try:
        # No polling Dwork, Docker or any third-party service when idle.
        while bus.connected:
            await asyncio.sleep(5)
            if not runner.busy and time.monotonic() - runner.last_request >= IDLE_SECONDS:
                break
    finally:
        bus.disconnect()


async def activate(dwork, action, match_id):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RunnerError("Review requires a visible interactive terminal.")
    command = await checked_dwork(dwork)
    workspace = resolve_match(await read_inventory(command), match_id)
    arguments = lifecycle_args(action, workspace)
    print(f"Dwork workspace: {workspace.name}\nDirectory: {workspace.path}\n", flush=True)
    # exec preserves the actual Konsole PTY, rather than imitating the CLI prompt.
    os.execve(command, [command, *arguments], clean_env())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dwork", help="Absolute path to the installed Dwork CLI")
    parser.add_argument("--activate", nargs=2, metavar=("ACTION", "MATCH_ID"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.activate:
            asyncio.run(activate(args.dwork, *args.activate))
        else:
            asyncio.run(serve(args.dwork))
    except (RunnerError, OSError) as error:
        print(f"Dwork KRunner: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

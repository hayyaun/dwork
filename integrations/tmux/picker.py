#!/usr/bin/env python3
"""Dwork's optional tmux picker. Lifecycle and human prompts stay in Dwork."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
ACTIONS = {"1": "open", "2": "up", "3": "switch", "4": "down"}
TIMEOUT = 15


def environment():
    env = dict(os.environ)
    # Even an empty value enables the graphical confirmation protocol.
    env.pop("DWORK_FRONTEND_DIR", None)
    return env


def executable():
    # User-owned environment only; never read a project-local executable setting.
    override = os.environ.get("DWORK_EXECUTABLE")
    if override and not os.path.isabs(override):
        raise ValueError("DWORK_EXECUTABLE must be an absolute path.")
    directories = [part for part in os.environ.get("PATH", os.defpath).split(os.pathsep)
                   if os.path.isabs(part)]
    directories.append(str(Path.home() / ".local/bin"))
    resolved = shutil.which(override or "dwork", path=os.pathsep.join(directories))
    if not resolved:
        raise ValueError("Dwork executable not found. Install Dwork or set DWORK_EXECUTABLE.")
    return os.path.abspath(resolved)


def parse_inventory(output):
    value = json.loads(output)
    if (not isinstance(value, dict)
            or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1 or value.get("scope") != "registered"
            or not isinstance(value.get("workspaces"), list)):
        raise ValueError("Unsupported Dwork inventory; Dwork CLI 0.7.0+ is required.")
    names = set()
    for row in value["workspaces"]:
        if (not isinstance(row, dict) or not isinstance(row.get("name"), str)
                or not NAME.fullmatch(row["name"]) or row["name"] in names
                or not isinstance(row.get("path"), str) or not os.path.isabs(row["path"])
                or any(char in row["path"] for char in "\0\r\n")
                or type(row.get("directory_available")) is not bool):
            raise ValueError("Invalid Dwork workspace inventory.")
        names.add(row["name"])
    return value["workspaces"]


def printable(value):
    return "".join(char if char.isprintable() else "?" for char in str(value))


def count(value):
    return type(value) is int and value >= 0


def format_workspace(row):
    status = row.get("status")
    detail = [printable(status) if isinstance(status, str) else "unknown"]
    containers = row.get("containers")
    if isinstance(containers, dict) and all(count(containers.get(k)) for k in ("running", "total")):
        detail.append(f"{containers['running']}/{containers['total']} containers")
    else:
        detail.append("containers unknown")
    tasks = row.get("tasks")
    if isinstance(tasks, dict) and all(count(tasks.get(k)) for k in ("running", "unresolved")):
        detail.append(f"{tasks['running']} tasks; {tasks['unresolved']} unresolved")
    services = row.get("host_services")
    if isinstance(services, list):
        states = [service.get("state") if isinstance(service, dict) else None
                  for service in services]
        active = sum(state in ("active", "reloading") for state in states)
        unknown = any(state not in ("active", "reloading", "inactive", "failed", "missing",
                                    "activating", "deactivating") for state in states)
        detail.append(f"{active}{'+' if unknown else ''}/{len(services)} host services")
    if row.get("protected") is True or row.get("temporary_locked") is True:
        detail.append("protected")
    return f"{row['name']} [{', '.join(detail)}]  {printable(row['path'])}"


def inventory(exe):
    result = subprocess.run([exe, "list", "--json"], capture_output=True,
                            text=True, timeout=TIMEOUT, env=environment(), check=False)
    if result.returncode:
        raise ValueError(f"Inventory failed (exit {result.returncode}): {printable(result.stderr)}")
    return parse_inventory(result.stdout)


def lifecycle_argv(exe, action, name):
    if action not in ("up", "switch", "down") or not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("Invalid lifecycle action or workspace name.")
    return [exe, action, name] + (["--confirm-plan"] if action != "down" else [])


def get_fresh(exe, row):
    for current in inventory(exe):
        if current["name"] == row["name"] and current["path"] == row["path"]:
            return current
    raise ValueError("Workspace registration changed; select it again.")


def open_shell(row):
    if not row["directory_available"] or not Path(row["path"]).is_dir():
        raise ValueError("Workspace directory unavailable.")
    shell = os.environ.get("SHELL", "/bin/sh")
    if not os.path.isabs(shell) or not os.access(shell, os.X_OK):
        shell = "/bin/sh"
    os.chdir(row["path"])
    # Replace the picker only after the explicit Open action, not after a
    # lifecycle exit: the CLI can return zero when a plan was declined.
    os.execve(shell, [shell, "-i"], environment())


def run(exe):
    while True:
        rows = inventory(exe)
        print("\nDwork workspaces (current observation; not readiness)")
        if not rows:
            print("No registered workspaces. Use dwork register first.")
            return
        for index, row in enumerate(rows, 1):
            print(f"  {index}. {format_workspace(row)}")
        print("  r. Refresh    q. Close")
        selection = input("Workspace: ").strip()
        if selection.lower() in ("q", ""):
            return
        if selection.lower() == "r":
            continue
        if not selection.isascii() or not selection.isdigit() or len(selection) > 12:
            print("Choose a workspace number.")
            continue
        index = int(selection)
        if not 1 <= index <= len(rows):
            print("Choose a workspace number.")
            continue
        row = rows[index - 1]
        print(f"\n{row['name']}: 1. Open shell in folder; 2. Start; 3. Switch; 4. Stop; Enter. Cancel")
        action = ACTIONS.get(input("Action: ").strip())
        if action is None:
            continue
        try:
            current = get_fresh(exe, row)
            if action == "open":
                open_shell(current)
                return
            # Inherit this tmux PTY, not captured stdin. No approval is sent.
            result = subprocess.run(lifecycle_argv(exe, action, current["name"]),
                                    env=environment(), check=False)
            print(f"Dwork CLI exited ({result.returncode}); review output (exit 0 can include cancellation).")
            input("Enter to return to workspace list: ")
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            print(printable(error), file=sys.stderr)


def main():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Dwork picker needs an interactive terminal.", file=sys.stderr)
        return 1
    try:
        run(executable())
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(printable(error), file=sys.stderr)
        try:
            input("Enter to close: ")
        except (EOFError, KeyboardInterrupt):
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Install or remove the Dwork KRunner provider for the current user."""
import argparse
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

SERVICE = "io.github.hayyaun.dwork.KRunner"
SOURCE = Path(__file__).resolve().parent


def data_root():
    path = Path(os.environ.get("XDG_DATA_HOME", ""))
    return path if path.is_absolute() else Path.home() / ".local/share"


def quote(value):
    value = str(value)
    if any(c in value for c in ("\n", "\r", "\0")):
        raise ValueError("D-Bus Exec paths cannot contain control characters.")
    # D-Bus Exec uses g_shell_parse_argv; arguments are literal, not a shell script.
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(name, 0o644)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def install(root, interpreter, dwork=None, uninstall=False):
    runtime = root / "dwork-krunner/dwork_runner.py"
    metadata = root / "krunner/dbusplugins" / (SERVICE + ".desktop")
    service = root / "dbus-1/services" / (SERVICE + ".service")
    icon = root / "icons/hicolor/scalable/apps" / (SERVICE + ".svg")
    if uninstall:
        for path in (service, metadata, runtime, icon):
            path.unlink(missing_ok=True)
        return
    # Validate all arguments before touching existing registration files.
    if not os.path.isabs(interpreter) or not os.access(interpreter, os.X_OK):
        raise ValueError("Python must be an absolute executable path.")
    if dwork and (not os.path.isabs(dwork) or not os.path.isfile(dwork)
                  or not os.access(dwork, os.X_OK)):
        raise ValueError("--dwork must be an absolute executable file.")
    args = [interpreter, runtime]
    if dwork:
        args += ["--dwork", dwork]
    definition = "[D-BUS Service]\nName=" + SERVICE + "\nExec=" + " ".join(map(quote, args)) + "\n"
    atomic_write(runtime, (SOURCE / "dwork_runner.py").read_bytes())
    atomic_write(metadata, (SOURCE / (SERVICE + ".desktop")).read_bytes())
    atomic_write(icon, (SOURCE / "dwork.svg").read_bytes())
    atomic_write(service, definition.encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dwork", help="Absolute path to the installed Dwork executable")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    if not args.uninstall and importlib.util.find_spec("dbus_next") is None:
        parser.error("dbus-next must be installed in this Python environment first (requirements.txt).")
    try:
        install(data_root(), sys.executable, args.dwork, args.uninstall)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print("Removed Dwork KRunner." if args.uninstall else "Installed Dwork KRunner.")
    print("Log out and back in to refresh Plasma's runner list and the D-Bus service.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

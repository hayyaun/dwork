"""Kitty's current-window tab transport, isolated from the user's other windows."""

import argparse
import fcntl
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import time


def launch_current(cwd, title, command, root=None):
    root = (
        root or Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "dwork-kitty"
    )
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Dwork Kitty socket directory must be private and user-owned")
    control = root / "control.sock"
    address = "unix:" + str(control)
    fd = os.open(root / "launch.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if control.exists() or control.is_symlink():
            info = control.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                raise ValueError("Unexpected Kitty socket path")
            # Clean up only our stale socket after a failed connection. Never
            # retry a remote launch that might already have created a tab.
            with socket.socket(socket.AF_UNIX) as probe:
                try:
                    probe.connect(str(control))
                except ConnectionRefusedError:
                    control.unlink()
                else:
                    return subprocess.run(
                        [
                            "kitty",
                            "@",
                            "--to",
                            address,
                            "launch",
                            "--type",
                            "tab",
                            "--cwd",
                            cwd,
                            "--tab-title",
                            title,
                            "--",
                            *command,
                        ],
                        timeout=10,
                    ).returncode
        # First current-window task opens its own Dwork window. Only subsequent
        # current-window tasks reuse that private socket; no global setting.
        child = subprocess.Popen(
            [
                "kitty",
                "--listen-on",
                address,
                "-o",
                "allow_remote_control=socket-only",
                "--directory",
                cwd,
                "--title",
                title,
                "--",
                *command,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(50):
            if control.is_socket():
                return 0
            if child.poll() is not None:
                return child.returncode
            time.sleep(0.1)
        # Do not silently duplicate the task if the socket didn't appear.
        print(
            "Kitty started but its private control socket did not appear; inspect the task window.",
            file=sys.stderr,
        )
        return 1
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("missing command")
    return launch_current(args.cwd, args.title, command)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Dwork Kitty: {error}", file=sys.stderr)
        sys.exit(1)

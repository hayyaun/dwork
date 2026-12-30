#!/usr/bin/env python3
"""One short-lived Dwork operation at a time; no idle background daemon.

The Dwork CLI owns live plans, locks, tasks and consent. The runner only
transports output and exact-ID replies through a private runtime directory.
"""

import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid


def atomic(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        json.dump(value, handle)
        tmp = handle.name
    os.replace(tmp, path)


def read(path, default=None):
    try:
        value = json.loads(path.read_text())
        # All runtime documents are objects; never pass a scalar or list to
        # callers expecting state, prompt or reply mappings.
        return value if isinstance(value, dict) else default
    except (OSError, ValueError, RecursionError):
        return default


def base_dir(*, create=True):
    root = (
        Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        / "hayyaun-dwork-noctalia"
    )
    if create:
        root.mkdir(mode=0o700, exist_ok=True)
    elif not root.exists():
        return None
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Invalid private operation directory")
    return root


def current(root):
    value = read(root / "current.json", {})
    sid = value.get("id", "") if isinstance(value, dict) else ""
    return root / sid if isinstance(sid, str) and re.fullmatch(r"[0-9a-f]{32}", sid) else None


def resolve_dwork(source):
    executable = shutil.which("dwork")
    user_launcher = Path.home() / ".local/bin/dwork"
    if not executable and user_launcher.is_file() and os.access(user_launcher, os.X_OK):
        executable = str(user_launcher)
    if executable:
        command = [executable]
    elif source and Path(source).expanduser().is_file():
        command = [sys.executable, "-B", str(Path(source).expanduser().resolve())]
    else:
        raise ValueError("Dwork executable unavailable; Workspaces requires Dwork 0.7.0 or newer")
    try:
        result = subprocess.run(
            [*command, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Could not check the installed Dwork version") from None
    match = re.fullmatch(r"dwork\s+(\d+)\.(\d+)\.(\d+)", result.stdout.strip())
    if result.returncode or not match or tuple(map(int, match.groups())) < (0, 7, 0):
        raise ValueError(
            "Workspaces requires Dwork 0.7.0 or newer; upgrade before using native operations"
        )
    return command


def make_command(action, name, source):
    if action not in {"up", "switch", "down", "lock", "unlock", "register"}:
        raise ValueError("Unsupported action")
    command = resolve_dwork(source)
    if action == "register":
        directory = Path(name).expanduser().resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("Workspace directory unavailable")
        return command + ["scan", "--add", str(directory)], str(Path.home())
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError("Invalid workspace name")
    command += [action, name]
    if action in {"up", "switch"}:
        command.append("--confirm-plan")
    return command, str(Path.home())


def add_selected(root, directory, source):
    """Fast one-shot registration, with the same version gate and operation lock."""
    command, cwd = make_command("register", directory, source)
    fd = os.open(root / "operation.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A Dwork operation is already running") from None
        try:
            res = subprocess.run(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=12,
            )
        except subprocess.TimeoutExpired:
            raise ValueError(
                "Registration timed out; refresh the workspace list before retrying"
            ) from None
        if res.returncode:
            raise ValueError(
                res.stderr.strip() or res.stdout.strip() or "Dwork registration failed"
            )
        return {"registered": True}
    finally:
        os.close(fd)


def start(root, action, name, source):
    command, cwd = make_command(action, name, source)
    lock_fd = os.open(root / "operation.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A Dwork operation is already running") from None
        sid = uuid.uuid4().hex
        session = root / sid
        session.mkdir(mode=0o700)
        atomic(session / "state.json", {"id": sid, "action": action, "name": name, "running": True})
        atomic(root / "current.json", {"id": sid})
        try:
            # The worker inherits the lock for its lifetime. No process group
            # kill or background service is needed; Dwork owns its task lifecycles.
            subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "worker",
                    sid,
                    str(lock_fd),
                    cwd,
                    *command,
                ],
                pass_fds=(lock_fd,),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            atomic(
                session / "state.json",
                {"id": sid, "action": action, "name": name, "running": False, "exit_code": 1},
            )
            raise
        return status(root)
    finally:
        os.close(lock_fd)


def worker(root, sid, lock_fd, cwd, command):
    session = root / sid
    state = read(session / "state.json", {})
    env = dict(os.environ, DWORK_FRONTEND_DIR=str(session), PYTHONUNBUFFERED="1", NO_COLOR="1")
    code = 1
    try:
        with (session / "output.log").open("w") as log:
            try:
                code = subprocess.run(
                    command,
                    cwd=cwd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                ).returncode
            except OSError as error:
                print(f"Failed to execute Dwork: {error}", file=log)
    finally:
        state.update(running=False, exit_code=code)
        atomic(session / "state.json", state)
        os.close(lock_fd)


def status(root):
    session = current(root)
    if not session:
        return {"running": False}
    state = read(session / "state.json", {})
    if state.get("id") != session.name or type(state.get("running")) is not bool:
        return {"running": False, "exit_code": 1, "error": "Operation state missing or invalid"}
    if state.get("running"):
        fd = os.open(root / "operation.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                # A dead runner must not look busy forever or imply success.
                state.update(
                    running=False,
                    exit_code=1,
                    error="Operation worker exited unexpectedly; inspect Dwork status",
                )
                atomic(session / "state.json", state)
        finally:
            os.close(fd)
    prompt = read(session / "prompt.json", {})
    reply = read(session / "reply.json", {})
    if (
        state.get("running")
        and prompt.get("pending") is True
        and isinstance(prompt.get("id"), str)
        and re.fullmatch(r"[a-f0-9]{32}", prompt["id"])
        and isinstance(prompt.get("prompt"), str)
        and reply.get("id") != prompt["id"]
    ):
        state["prompt"] = prompt
    try:
        with (session / "output.log").open("rb") as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - 24000))
            state["output"] = handle.read().decode("utf-8", errors="replace")
    except OSError:
        state["output"] = ""
    return state


def answer(root, sid, token, approve):
    session = current(root)
    if not session or session.name != sid:
        raise ValueError("Operation changed")
    # Serialize replies independently of the held operation lock.
    fd = os.open(root / "reply.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        state = status(root)
        prompt = state.get("prompt") or {}
        if (
            not state.get("running")
            or prompt.get("id") != token
            or not re.fullmatch(r"[0-9a-f]{32}", token)
        ):
            raise ValueError("Confirmation is stale or already answered")
        atomic(session / "reply.json", {"id": token, "approve": approve})
        return {"answered": True}
    finally:
        os.close(fd)


def main(argv):
    if argv in (["status"], ["status", "wait"]):
        # Bounded delayed read for the visible panel’s callback-driven polling.
        if argv == ["status", "wait"]:
            time.sleep(0.75)
        root = base_dir(create=False)
        print(
            json.dumps(status(root) if root is not None else {"running": False}, ensure_ascii=True)
        )
        return 0
    root = base_dir()
    if argv[:1] == ["worker"]:
        worker(root, argv[1], int(argv[2]), argv[3], argv[4:])
        return 0
    if argv[:1] == ["start"] and len(argv) == 4:
        result = start(root, *argv[1:])
    elif argv[:1] == ["add"] and len(argv) == 3:
        result = add_selected(root, *argv[1:])
    elif argv[:1] == ["answer"] and len(argv) == 4 and argv[3] in {"yes", "no"}:
        result = answer(root, argv[1], argv[2], argv[3] == "yes")
    else:
        raise ValueError("Unsupported frontend request")
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)

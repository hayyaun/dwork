"""Native tmux binding/window smoke, isolated socket and host-only registry."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
INTEGRATION = HERE.parent
ROOT = HERE.parents[2]


def main():
    tmux = shutil.which("tmux")
    if not tmux:
        raise RuntimeError("Install tmux 3.2+ for the native smoke.")
    with tempfile.TemporaryDirectory(prefix="dwork-tmux-native-") as temp:
        root = Path(temp)
        socket = str(root / "tmux.sock")
        bindir = root / "bin"
        bindir.mkdir()
        # A private tmux wrapper makes plugin setup target only this test server.
        tmux_wrapper = bindir / "tmux"
        tmux_wrapper.write_text(f"#!/bin/sh\nexec {shlex.quote(tmux)} -S {shlex.quote(socket)} \"$@\"\n")
        tmux_wrapper.chmod(0o755)
        exe = root / "dwork CLI"
        exe.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -B "
                       f"{shlex.quote(str(ROOT / 'lib/dwork.py'))} \"$@\"\n")
        exe.chmod(0o755)
        project = root / "Atlas #name %"
        project.mkdir()
        (project / "dwork.yml").write_text(
            "version: 1\nname: Atlas\ncompose: {enabled: false}\nconfirm: false\n")
        env = {**os.environ, "XDG_STATE_HOME": str(root / "state"),
               "XDG_DATA_HOME": str(root / "data"), "DWORK_EXECUTABLE": str(exe),
               "PATH": str(bindir) + os.pathsep + os.environ["PATH"], "TERM": "xterm"}
        env.pop("TMUX", None)
        env.pop("DWORK_FRONTEND_DIR", None)
        subprocess.run([str(exe), "register", "Atlas"], cwd=project, env=env, check=True)
        before = subprocess.check_output([str(exe), "list", "--json"], env=env)
        env["DWORK_FRONTEND_DIR"] = str(root / "not-a-consent-directory")

        def invoke(*args, output=False):
            return subprocess.run([str(tmux_wrapper), *args], env=env, check=True,
                                  text=True, capture_output=output).stdout

        def await_text(needle):
            for _ in range(100):
                captured = invoke("capture-pane", "-p", "-t", "test:Dwork", output=True)
                if needle in captured:
                    return
                time.sleep(0.1)
            raise RuntimeError(f"Timeout waiting for {needle!r}: {captured}")

        try:
            invoke("-f", "/dev/null", "new-session", "-d", "-s", "test", "-x", "120", "-y", "40")
            # Reloading plugin should preserve the installed original binding.
            subprocess.run([str(INTEGRATION / "dwork.tmux")], env=env, check=True)
            binding = invoke("list-keys", "-T", "prefix", "M-d", output=True)
            assert "new-window" in binding and "picker.py" in binding, binding
            subprocess.run([str(INTEGRATION / "dwork.tmux")], env=env, check=True)
            assert binding == invoke("list-keys", "-T", "prefix", "M-d", output=True)
            # Same command and argv as the installed key binding; no regular client used.
            python = shutil.which("python3", path=env["PATH"])
            invoke("new-window", "-n", "Dwork", "--", python, str(INTEGRATION / "picker.py"))
            await_text("Workspace:")
            invoke("send-keys", "-t", "test:Dwork", "1", "Enter")
            await_text("Action:")
            invoke("send-keys", "-t", "test:Dwork", "2", "Enter")
            await_text("Apply the listed workspace plan")
            invoke("send-keys", "-t", "test:Dwork", "n", "Enter")
            await_text("Cancelled; nothing changed.")
            invoke("send-keys", "-t", "test:Dwork", "Enter", "q", "Enter")
            env.pop("DWORK_FRONTEND_DIR", None)
            assert before == subprocess.check_output([str(exe), "list", "--json"], env=env)
            print("PASS: native tmux setup, binding, interactive plan and decline")
        finally:
            subprocess.run([str(tmux_wrapper), "kill-server"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


if __name__ == "__main__":
    main()

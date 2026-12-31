"""Headless Neovim smoke using the actual checkout CLI and isolated registry."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def main():
    nvim = os.environ.get("NVIM", "nvim")
    with tempfile.TemporaryDirectory(prefix="dwork-neovim-") as temp:
        root = Path(temp)
        exe = root / "dwork CLI"
        exe.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -B "
                       f"{shlex.quote(str(ROOT / 'lib/dwork.py'))} \"$@\"\n")
        exe.chmod(0o755)
        project = root / "Atlas #name %"
        project.mkdir()
        (project / "dwork.yml").write_text(
            "version: 1\nname: Atlas\ncompose: {enabled: false}\nconfirm: false\n")
        env = {**os.environ, "XDG_STATE_HOME": str(root / "state"),
               "XDG_DATA_HOME": str(root / "data"), "XDG_CONFIG_HOME": str(root / "config"),
               "XDG_CACHE_HOME": str(root / "cache"), "DWORK_TEST_EXECUTABLE": str(exe),
               "DWORK_TEST_PROJECT": str(project)}
        env.pop("DWORK_FRONTEND_DIR", None)
        subprocess.run([str(exe), "register", "Atlas"], cwd=project, env=env, check=True)
        before = subprocess.check_output([str(exe), "list", "--json"], env=env)
        # Inherited frontend marker must be completely removed by the plugin.
        env["DWORK_FRONTEND_DIR"] = str(root / "not-a-consent-directory")
        subprocess.run([nvim, "--headless", "-u", "NONE", "-i", "NONE", "-n",
                        "-l", str(HERE / "headless.lua")], cwd=root, env=env,
                       check=True, timeout=45)
        env.pop("DWORK_FRONTEND_DIR", None)
        assert before == subprocess.check_output([str(exe), "list", "--json"], env=env)
        print("PASS: disposable registry observation unchanged")


if __name__ == "__main__":
    main()

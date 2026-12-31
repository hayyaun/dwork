# SPDX-License-Identifier: GPL-2.0-or-later
"""Headless contract and actual Dwork terminal tests; no live workloads."""
import errno
import json
import os
from pathlib import Path
import pty
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
GJS = shutil.which("gjs")

@unittest.skipUnless(GJS, "GJS runtime required for actual adapter tests")
class RealCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dwork-gnome-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = {**os.environ, "HOME": str(self.root), "XDG_STATE_HOME": str(self.root / "state")}
        self.env.pop("DWORK_FRONTEND_DIR", None)
        self.executable = self.root / "dwork cli"
        self.executable.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable)
                                   + " -B " + shlex.quote(str(REPO / "lib/dwork.py")) + ' "$@"\n')
        self.executable.chmod(0o700)
        self.projects = {}
        for name in ("Atlas", "Beacon"):
            folder = self.root / (name + " ; literal directory")
            folder.mkdir()
            (folder / "dwork.yml").write_text('version: 1\ncompose:\n  enabled: false\nconfirm: false\n')
            result = subprocess.run([str(self.executable), "register", name], cwd=folder,
                                    input="y\n", text=True, capture_output=True, env=self.env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.projects[name] = folder
        self.registry = self.root / "state/dwork/workspaces.json"
        self.before = self.registry.read_bytes()

    def args(self, command, *extra):
        return [GJS, "-m", str(ROOT / "dwork_client.js"), command,
                "--executable=" + str(self.executable), *map(str, extra)]

    def run_helper(self, command, *extra, env=None):
        return subprocess.run(self.args(command, *extra), env=env or self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              stdin=subprocess.DEVNULL, text=True, timeout=10)

    def assert_unchanged(self):
        self.assertEqual(self.registry.read_bytes(), self.before)

    def test_readonly_list_folder_and_changed_registration(self):
        result = self.run_helper("list")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)["workspaces"]
        self.assertEqual([row["name"] for row in rows], ["Atlas", "Beacon"])
        self.assertTrue(all(row["status"] == "host_only" for row in rows))
        self.assertTrue(all(row["tasks"]["running"] == 0 for row in rows))
        folder = self.run_helper("folder", "Atlas", self.projects["Atlas"])
        self.assertEqual(json.loads(folder.stdout), str(self.projects["Atlas"]))
        stale = self.run_helper("launch", "switch", "Atlas", self.projects["Beacon"])
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn("registration changed", stale.stderr)
        self.assert_unchanged()

    def test_no_tty_fails_closed(self):
        result = self.run_helper("run", "switch", "Atlas", self.projects["Atlas"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("interactive terminal", result.stderr)
        self.assert_unchanged()

    def test_terminal_handoff_preserves_argv(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        logfile = self.root / "argv.json"
        terminal = bin_dir / "xdg-terminal-exec"
        terminal.write_text("#!" + sys.executable + "\nimport json, os, sys\n"
                            + f"open({str(logfile)!r}, 'w').write(json.dumps([sys.argv[1:], os.environ.get('DWORK_FRONTEND_DIR')]))\n")
        terminal.chmod(0o700)
        env = {**self.env, "PATH": str(bin_dir) + os.pathsep + self.env.get("PATH", ""),
               "DWORK_FRONTEND_DIR": str(self.root / "untrusted")}
        result = self.run_helper("launch", "up", "Atlas", self.projects["Atlas"], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        argv, inherited_frontend = json.loads(logfile.read_text())
        self.assertIsNone(inherited_frontend)
        self.assertEqual(argv, ["--", GJS, "-m", str(ROOT / "dwork_client.js"),
                                "run", "--executable=" + str(self.executable), "up", "Atlas",
                                str(self.projects["Atlas"])])
        self.assert_unchanged()

    def decline_terminal_plan(self, action):
        master, slave = pty.openpty()
        inherited_frontend = self.root / "inherited-frontend"
        inherited_frontend.mkdir(exist_ok=True)
        env = {**self.env, "DWORK_FRONTEND_DIR": str(inherited_frontend)}
        proc = subprocess.Popen(self.args("run", action, "Atlas", self.projects["Atlas"]),
                                stdin=slave, stdout=slave, stderr=slave, env=env)
        os.close(slave)
        output = b""
        declined = closed = False
        try:
            end = time.monotonic() + 15
            while time.monotonic() < end:
                ready, _, _ = select.select([master], [], [], 0.1)
                if ready:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError as exc:
                        if exc.errno == errno.EIO:
                            break
                        raise
                    if not chunk:
                        break
                    output += chunk
                    if b"(y/N)" in output and not declined:
                        os.write(master, b"n\n")
                        declined = True
                    if b"Press Enter to close" in output and not closed:
                        os.write(master, b"\n")
                        closed = True
                if proc.poll() is not None and not ready:
                    break
            code = proc.wait(timeout=2)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)
        transcript = output.decode("utf-8", "replace")
        self.assertEqual(code, 0, transcript)
        self.assertTrue(declined, transcript)
        self.assertIn("confirmation: required", transcript)
        self.assertIn("Cancelled; nothing changed.", transcript)
        self.assertFalse(list(inherited_frontend.iterdir()))
        self.assert_unchanged()

    def test_start_and_switch_require_real_terminal_consent_even_if_opted_out(self):
        for action in ("up", "switch"):
            with self.subTest(action=action):
                self.decline_terminal_plan(action)


if __name__ == "__main__":
    unittest.main()

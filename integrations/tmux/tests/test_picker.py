"""Integration smoke: real interactive CLI against a disposable host-only registry."""
import errno
import json
import os
from pathlib import Path
import pty
import select
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
INTEGRATION = HERE.parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(INTEGRATION))
import picker


class PickerTests(unittest.TestCase):
    def test_schema_and_display(self):
        row = {"name": "Atlas", "path": "/tmp/space #here",
               "directory_available": True, "status": "future_status",
               "containers": None, "host_services": [{"state": "unavailable"}]}
        value = {"schema_version": 1, "scope": "registered", "workspaces": [row]}
        self.assertEqual(picker.parse_inventory(json.dumps(value)), [row])
        self.assertIn("containers unknown", picker.format_workspace(row))
        self.assertIn("0+/1 host services", picker.format_workspace(row))
        self.assertIn("future_status", picker.format_workspace(row))
        self.assertNotIn("\x1b", picker.printable("\x1b[31m"))
        for change in ({"schema_version": True}, {"schema_version": 2}, {"scope": "current"},
                       {"workspaces": [row, row]},
                       {"workspaces": [{**row, "name": "--help"}]},
                       {"workspaces": [{**row, "path": "relative"}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                picker.parse_inventory(json.dumps({**value, **change}))

    def test_allowlisted_literal_argv(self):
        self.assertEqual(picker.lifecycle_argv("/some path/dwork", "up", "Atlas"),
                         ["/some path/dwork", "up", "Atlas", "--confirm-plan"])
        self.assertEqual(picker.lifecycle_argv("dwork", "switch", "Atlas"),
                         ["dwork", "switch", "Atlas", "--confirm-plan"])
        self.assertEqual(picker.lifecycle_argv("dwork", "down", "Atlas"),
                         ["dwork", "down", "Atlas"])
        for action, name in (("up", "--help"), ("up", "x;echo foo"), ("delete", "Atlas")):
            with self.subTest(action=action, name=name), self.assertRaises(ValueError):
                picker.lifecycle_argv("dwork", action, name)

    def test_changed_registration_fails_closed(self):
        with patch.object(picker, "inventory", return_value=[{"name": "Atlas", "path": "/new"}]):
            with self.assertRaisesRegex(ValueError, "registration changed"):
                picker.get_fresh("dwork", {"name": "Atlas", "path": "/old"})

    def test_install_binding_argv_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            tmux = directory / "tmux"
            tmux.write_text(f"#!{sys.executable}\n"
                            "import json, os, sys\n"
                            "with open(os.environ['TEST_LOG'], 'a') as log:\n"
                            "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                            "if sys.argv[1] == 'list-keys':\n"
                            "    sys.exit(int(os.environ['TEST_KEY_MISSING']))\n")
            tmux.chmod(0o755)
            log = directory / "log"
            env = {**os.environ, "PATH": str(directory) + os.pathsep + os.environ["PATH"],
                   "TEST_LOG": str(log), "TEST_KEY_MISSING": "1"}
            subprocess.run([str(INTEGRATION / "dwork.tmux")], env=env, check=True)
            seen = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(seen[-1][:7], ["bind-key", "-T", "prefix", "M-d",
                                           "new-window", "-n", "Dwork"])
            self.assertEqual(seen[-1][-3], "--")
            self.assertEqual(seen[-1][-1], str(INTEGRATION / "picker.py"))
            log.unlink()
            env["TEST_KEY_MISSING"] = "0"
            subprocess.run([str(INTEGRATION / "dwork.tmux")], env=env, check=True)
            self.assertNotIn("bind-key", log.read_text())

    def test_real_interactive_decline(self):
        with tempfile.TemporaryDirectory(prefix="dwork-tmux-") as temp:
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
                   "XDG_DATA_HOME": str(root / "data"), "DWORK_EXECUTABLE": str(exe)}
            env.pop("DWORK_FRONTEND_DIR", None)
            subprocess.run([str(exe), "register", "Atlas"], cwd=project, env=env, check=True)
            before = subprocess.check_output([str(exe), "list", "--json"], env=env)
            env["DWORK_FRONTEND_DIR"] = str(root / "not-a-consent-directory")
            master, slave = pty.openpty()
            process = subprocess.Popen([sys.executable, "-B", str(INTEGRATION / "picker.py")],
                                       stdin=slave, stdout=slave, stderr=slave, env=env, cwd=root)
            os.close(slave)
            result = b""

            def await_text(needle):
                nonlocal result
                deadline = time.monotonic() + 10
                while needle not in result:
                    if time.monotonic() >= deadline:
                        self.fail(f"Timeout waiting for {needle!r}: {result!r}")
                    if select.select([master], [], [], 0.1)[0]:
                        try:
                            data = os.read(master, 4096)
                        except OSError as error:
                            if error.errno == errno.EIO:
                                self.fail(f"Picker closed: {result!r}")
                            raise
                        self.assertTrue(data)
                        result += data

            try:
                await_text(b"Workspace: ")
                self.assertIn(b"Atlas [host_only", result)
                os.write(master, b"1\n")
                await_text(b"Action: ")
                os.write(master, b"2\n")
                await_text(b"Apply the listed workspace plan")
                self.assertNotIn(b"waiting for frontend confirmation", result)
                os.write(master, b"n\n")
                await_text(b"Cancelled; nothing changed.")
                await_text(b"Enter to return to workspace list:")
                os.write(master, b"\nq\n")
                self.assertEqual(process.wait(timeout=10), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                os.close(master)
            env.pop("DWORK_FRONTEND_DIR", None)
            self.assertEqual(before, subprocess.check_output([str(exe), "list", "--json"], env=env))


if __name__ == "__main__":
    unittest.main()

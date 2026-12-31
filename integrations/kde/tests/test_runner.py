"""Schema, safety, actual D-Bus activation and safe real-CLI terminal tests."""

import asyncio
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
from unittest.mock import AsyncMock, patch

from dbus_next import Message
from dbus_next.service import ServiceInterface

HERE = Path(__file__).resolve()
INTEGRATION = HERE.parents[1]
ROOT = HERE.parents[3]
sys.path.insert(0, str(INTEGRATION))
import dwork_runner as runner  # noqa: E402
import install as installer  # noqa: E402


def inventory(*rows):
    return json.dumps({"schema_version": 1, "scope": "registered",
                       "docker": {}, "workspaces": list(rows)})


def row(**changes):
    return {
        "name": "Atlas", "path": "/projects/Atlas", "directory_available": True,
        "status": "docker_unavailable", "temporary_locked": False,
        "members": [{"protected": False, "kept": True}], "containers": None,
        "tasks": {"running": 0, "unresolved": 2},
        **changes,
    }


class UnitTests(unittest.TestCase):
    def test_schema_and_unknowns(self):
        rows = runner.parse_inventory(inventory(row(
            status="future_status", host_services=[
                {"name": "api", "driver": "systemd", "unit": "api", "state": "unknown"}
            ])))
        workspace = rows[0]
        self.assertIn("future_status", workspace.subtext())
        self.assertIn("containers unknown", workspace.subtext())
        self.assertIn("unknown states", workspace.subtext())
        self.assertIn("2 unresolved", workspace.subtext())
        self.assertIn("protected", workspace.subtext())

    def test_fails_closed_on_invalid_rows_and_schema(self):
        for bad in (row(name="--all"), row(path="./Atlas"), row(containers={"running": True, "total": 1}),
                    row(tasks={"running": -1, "unresolved": 2}), row(host_services=None)):
            with self.assertRaises(runner.RunnerError):
                runner.parse_inventory(inventory(bad))
        with self.assertRaises(runner.RunnerError):
            runner.parse_inventory(inventory(row(), row()))
        with self.assertRaises(runner.RunnerError):
            runner.parse_inventory('{"schema_version":true,"scope":"registered","docker":{},"workspaces":[]}')

    def test_search_ignores_unrelated_queries_and_matches_name_or_path(self):
        rows = runner.parse_inventory(inventory(row(), row(name="Beta", path="/work/frontend")))
        self.assertEqual(runner.matching_workspaces(rows, "atlas"), [])
        self.assertEqual(runner.matching_workspaces(rows, "dworkspace"), [])
        self.assertEqual([w.name for w in runner.matching_workspaces(rows, "DWORK")], ["Atlas", "Beta"])
        self.assertEqual([w.name for w in runner.matching_workspaces(rows, "dwork FRONTEND")], ["Beta"])
        self.assertEqual([w.name for w in runner.matching_workspaces(rows, "dwork work beta")], ["Beta"])

    def test_changed_registration_and_action_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = runner.parse_inventory(inventory(row(path=directory)))[0]
            self.assertEqual(runner.lifecycle_args("up", workspace), ["up", "Atlas", "--confirm-plan"])
            self.assertEqual(runner.lifecycle_args("switch", workspace), ["switch", "Atlas", "--confirm-plan"])
            self.assertEqual(runner.lifecycle_args("down", workspace), ["down", "Atlas"])
            with self.assertRaises(runner.RunnerError):
                runner.lifecycle_args("up --yes", workspace)
            with self.assertRaises(runner.RunnerError):
                runner.resolve_match(runner.parse_inventory(inventory(row())), workspace.id)
            with self.assertRaises(runner.RunnerError):
                runner.resolve_match([workspace], "--anything")
            with patch.dict(os.environ, {"DWORK_FRONTEND_DIR": "/bad", "XDG_ACTIVATION_TOKEN": "old"}):
                self.assertNotIn("DWORK_FRONTEND_DIR", runner.clean_env())
                self.assertNotIn("XDG_ACTIVATION_TOKEN", runner.clean_env())
            with self.assertRaises(runner.RunnerError):
                runner.executable("dwork", "relative/path")

    def test_missing_directory_only_offers_stop(self):
        workspace = runner.parse_inventory(inventory(row(directory_available=False)))[0]
        self.assertEqual(workspace.actions(), ["down"])
        with self.assertRaises(runner.RunnerError):
            runner.lifecycle_args("switch", workspace)
        self.assertEqual(runner.lifecycle_args("down", workspace), ["down", "Atlas"])

    def test_dbus_methods_marshal_framework6_contract_and_match_is_read_only(self):
        provider = runner.Runner()
        methods = {method.name: method for method in ServiceInterface._get_methods(provider)}
        self.assertEqual(methods["Match"].in_signature, "s")
        self.assertEqual(methods["Match"].out_signature, "a(sssida{sv})")
        self.assertEqual(methods["Actions"].out_signature, "a(sss)")
        self.assertEqual(methods["Run"].in_signature, "ss")
        rows = runner.parse_inventory(inventory(row()))
        with patch.object(provider, "snapshot", AsyncMock(return_value=rows)) as snapshot, patch.object(runner, "launch") as launch:
            results = asyncio.run(methods["Match"].fn(provider, "dwork"))
            called = asyncio.run(methods["Match"].fn(provider, "not a Dwork query"))
            snapshot.assert_awaited_once_with()
            self.assertEqual(called, [])
            self.assertEqual(results[0][1], "Atlas")
            self.assertEqual(results[0][5]["actions"].value, ["open", "up", "switch", "down"])
            message = Message(signature=methods["Match"].out_signature, body=[results],
                              path=runner.OBJECT, interface=runner.INTERFACE, member="Match")
            self.assertTrue(message._marshall())
            asyncio.run(methods["Run"].fn(provider, rows[0].id, "switch --yes"))
            launch.assert_not_called()
            snapshot.assert_awaited_once_with()
        actions = methods["Actions"].fn(provider)
        message = Message(signature=methods["Actions"].out_signature, body=[actions],
                          path=runner.OBJECT, interface=runner.INTERFACE, member="Actions")
        self.assertTrue(message._marshall())

    def test_query_failures_are_coalesced_but_actions_recheck(self):
        provider = runner.Runner()

        async def check():
            with patch.object(runner, "checked_dwork", AsyncMock(side_effect=runner.RunnerError("not found"))) as version:
                for _ in range(3):
                    with self.assertRaises(runner.RunnerError):
                        await provider.snapshot()
                version.assert_awaited_once()
                with self.assertRaises(runner.RunnerError):
                    await provider.snapshot(fresh=True)
                self.assertEqual(version.await_count, 2)

        asyncio.run(check())

    def test_installer_does_not_touch_foreign_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "data with spaces"
            other = root / "krunner/dbusplugins/other.desktop"
            other.parent.mkdir(parents=True)
            other.write_text("unchanged")
            installer.install(root, sys.executable, dwork=sys.executable)
            service = root / "dbus-1/services" / (installer.SERVICE + ".service")
            args = shlex.split(service.read_text().split("Exec=")[1].strip())
            self.assertEqual(args, [sys.executable, str(root / "dwork-krunner/dwork_runner.py"),
                                    "--dwork", sys.executable])
            installer.install(root, sys.executable, uninstall=True)
            self.assertFalse(service.exists())
            self.assertEqual(other.read_text(), "unchanged")


class RealCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        runtime = self.home / "runtime"
        runtime.mkdir(mode=0o700)
        self.env = dict(os.environ, HOME=str(self.home), XDG_STATE_HOME=str(self.home / "state"),
                        XDG_DATA_HOME=str(self.home / "data with spaces"), XDG_RUNTIME_DIR=str(runtime))
        self.env.pop("DWORK_FRONTEND_DIR", None)
        self.env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.env["PATH"] = str(self.bin) + os.pathsep + os.environ.get("PATH", "")
        self.dwork = self.bin / "dwork"
        self.dwork.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) +
                             " -B " + shlex.quote(str(ROOT / "lib/dwork.py")) + ' "$@"\n')
        self.dwork.chmod(0o755)
        for name in ("Atlas", "Beacon"):
            workspace = self.home / name
            workspace.mkdir()
            (workspace / "dwork.yml").write_text(
                f"version: 1\nname: {name}\ncompose: {{enabled: false}}\nconfirm: false\n")
            self.run_cli("scan", "--add", str(workspace))
        self.registry = self.home / "state/dwork/workspaces.json"

    def run_cli(self, *args):
        return subprocess.check_output([str(self.dwork), *args], env=self.env)

    def test_noninteractive_activation_refuses(self):
        workspace = runner.parse_inventory(self.run_cli("list", "--json"))[0]
        before = self.registry.read_bytes()
        result = subprocess.run([sys.executable, str(INTEGRATION / "dwork_runner.py"),
                                 "--dwork", str(self.dwork), "--activate", "up", workspace.id],
                                env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"visible interactive terminal", result.stderr)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_actual_cli_preview_then_decline(self):
        workspace = next(w for w in runner.parse_inventory(self.run_cli("list", "--json")) if w.name == "Atlas")
        before = self.registry.read_bytes()
        master, slave = pty.openpty()
        proc = subprocess.Popen([sys.executable, str(INTEGRATION / "dwork_runner.py"),
                                 "--dwork", str(self.dwork), "--activate", "up", workspace.id],
                                env=dict(self.env, DWORK_FRONTEND_DIR="/must-not-be-used"),
                                stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        output = b""
        replied = False
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                ready, _, _ = select.select([master], [], [], 0.1)
                if ready:
                    try:
                        block = os.read(master, 65536)
                    except OSError:
                        break
                    if not block:
                        break
                    output += block
                if b"(y/N)" in output and not replied:
                    os.write(master, b"n\n")
                    replied = True
                if proc.poll() is not None and not ready:
                    break
            self.assertEqual(proc.wait(timeout=5), 0, output)
            self.assertTrue(replied, output)
            self.assertIn(b"Start plan:", output)
            self.assertIn(b"confirmation: required", output)
            self.assertIn(b"Cancelled; nothing changed.", output)
            self.assertEqual(self.registry.read_bytes(), before)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)

    @unittest.skipUnless(shutil.which("dbus-run-session"), "requires a session D-Bus daemon")
    @unittest.skipIf(os.getenv("DWORK_KRUNNER_SKIP_DBUS_TEST") == "1", "session bus unavailable in this sandbox")
    def test_dbus_activation_matching_and_terminal_handoff(self):
        receipt = self.home / "konsole-arguments.json"
        self.env["TEST_RECEIPT"] = str(receipt)
        fake_terminal = self.bin / "konsole"
        fake_terminal.write_text(
            "#!" + sys.executable + "\nimport json,sys,os\n"
            "with open(os.environ['TEST_RECEIPT'],'w') as f:\n"
            " json.dump([sys.argv[1:], 'DWORK_FRONTEND_DIR' in os.environ],f)\n")
        fake_terminal.chmod(0o755)
        root = Path(self.env["XDG_DATA_HOME"])
        installer.install(root, sys.executable, dwork=str(self.dwork))
        before = self.registry.read_bytes()
        subprocess.run(["dbus-run-session", "--", sys.executable, str(INTEGRATION / "tests/dbus_smoke.py"),
                        str(self.dwork), str(receipt)], env=self.env, check=True, timeout=45)
        args, leaked = json.loads(receipt.read_text())
        self.assertFalse(leaked)
        self.assertEqual(args[:4], ["--separate", "--hold", "-e", sys.executable])
        self.assertEqual(args[5:8], ["--dwork", str(self.dwork), "--activate"])
        self.assertEqual(args[8], "switch")
        self.assertRegex(args[9], r"^[0-9a-f]{64}$")
        self.assertEqual(self.registry.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

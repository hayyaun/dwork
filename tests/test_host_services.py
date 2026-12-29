"""Host services respect exact ownership, dependency order and existing plan consent."""

from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import dwork_config
import dwork_host
import dwork_registry
import dwork_status
import dwork_workspaces
from dwork_common import DworkError, HostService, Workspace
from dwork_config_parse import parse_config
from dwork_plans import ShutdownPlan, StartHostService, WaitHealthy, build_activation_plan


def definition(name, **kwargs):
    return {"name": name, "driver": "systemd-user", "unit": name + ".service", **kwargs}


class HostConfigurationTests(unittest.TestCase):
    def test_dependency_order_and_invalid_references(self):
        def config(rows):
            return parse_config(
                {"version": 1, "compose": {"enabled": False}, "host_services": rows}
            )

        web = definition("web", wait_for={"services": ["api"]})
        api = definition("api", healthcheck={"http": "http://localhost:8080/health"})
        self.assertEqual([x.name for x in config([web, api]).host_services], ["api", "web"])
        for rows in (
            [web],
            [api, api],
            [definition("api", wait_for={"services": ["api"]})],
            [definition("api", unit="--all.service")],
            [definition("api", unit="*.service")],
            [definition("api", healthcheck={"http": "http://example.org/health"})],
        ):
            with self.subTest(rows=rows), self.assertRaises(DworkError):
                config(rows)

    def test_environment_is_string_map_and_transient_only(self):
        def config(row):
            return parse_config(
                {"version": 1, "compose": {"enabled": False}, "host_services": [row]}
            )

        service = config(
            definition(
                "api",
                command=["echo"],
                environment={"GOSUMDB": "sum.golang.org https://example.test"},
            )
        ).host_services[0]
        self.assertEqual(service.environment, (("GOSUMDB", "sum.golang.org https://example.test"),))
        self.assertNotIn("environment", dwork_host.ownership(service))
        for row in (
            definition("api", environment={"A": "x"}),
            definition("api", command=["echo"], environment={"bad-name": "x"}),
            definition("api", command=["echo"], environment={"NUMBER": 1}),
        ):
            with self.assertRaises(DworkError):
                config(row)

    def test_cwd_must_remain_inside_project(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "dwork.yml").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "compose": {"enabled": False},
                        "host_services": [definition("api", cwd="..")],
                    }
                )
            )
            with self.assertRaisesRegex(DworkError, "inside the workspace"):
                dwork_config.load_workspace(root)

    def test_container_health_precedes_host_start_and_missing_blocks(self):
        service = HostService("api", "systemd-user", "api.service", "/tmp", containers=("db",))
        ws = Workspace("app", Path("/tmp"), {"db": {}}, host_services=(service,))
        container = {
            "Id": "db1",
            "Config": {
                "Labels": {"com.docker.compose.project": "app", "com.docker.compose.service": "db"}
            },
            "State": {"Status": "running", "Health": {"Status": "healthy"}},
        }
        plan = build_activation_plan(
            Path("/tmp"), [ws], [container], ShutdownPlan([], [], []), preview=False
        )
        self.assertIsInstance(plan.actions[0], WaitHealthy)
        self.assertIsInstance(plan.actions[1], StartHostService)
        with self.assertRaisesRegex(DworkError, "requires existing"):
            build_activation_plan(Path("/tmp"), [ws], [], ShutdownPlan([], [], []), preview=False)


class HostDriverTests(unittest.TestCase):
    def setUp(self):
        self.service = HostService("api", "systemd-user", "api.service", "/tmp", ("echo", "hello"))
        self.driver = dwork_host.SystemdUserDriver()

    def test_active_is_reused_and_missing_is_launched_with_exact_argv(self):
        with (
            patch.object(
                self.driver, "preflight", return_value=dwork_host.ServiceState("active", "123")
            ),
            patch.object(dwork_host, "run_command") as run,
        ):
            self.assertFalse(self.driver.start(self.service, timeout=1))
            run.assert_not_called()
        with (
            patch.object(self.driver, "preflight", return_value=dwork_host.ServiceState("missing")),
            patch.object(dwork_host, "run_command") as run,
        ):
            self.assertTrue(self.driver.start(self.service, timeout=1))
            args = run.call_args.args[0]
            self.assertEqual(args[:2], ["systemd-run", "--user"])
            self.assertIn("--unit=api.service", args)
            self.assertEqual(args[-3], "--")
            self.assertEqual(Path(args[-2]).name, "echo")
            self.assertEqual(args[-1], "hello")

    def test_transient_environment_does_not_change_controller_environment(self):
        service = HostService(
            "api",
            "systemd-user",
            "api.service",
            "/tmp",
            ("echo", "hello"),
            environment=(("DBUS_SESSION_BUS_ADDRESS", "fixture"),),
        )
        with (
            patch.object(self.driver, "preflight", return_value=dwork_host.ServiceState("missing")),
            patch.object(dwork_host, "run_command") as run,
        ):
            self.driver.start(service, timeout=1)
            self.assertIn("--setenv=DBUS_SESSION_BUS_ADDRESS=fixture", run.call_args.args[0])
            self.assertNotIn("env", run.call_args.kwargs)

    def test_inspect_rejects_wrong_directory_and_alias(self):
        for unit, cwd in (("api.service", "/"), ("other.service", "/tmp")):
            with (
                patch.object(sys, "platform", "linux"),
                patch.object(dwork_host.shutil, "which", return_value="/bin/systemctl"),
                patch.object(
                    dwork_host,
                    "run_command",
                    return_value=f"Id={unit}\nLoadState=loaded\nActiveState=active\nWorkingDirectory={cwd}\nInvocationID=abc\n",
                ),
            ):
                with self.assertRaises(DworkError):
                    self.driver.inspect(self.service)

    def test_changed_invocation_cannot_be_stopped(self):
        with (
            patch.object(
                self.driver, "inspect", return_value=dwork_host.ServiceState("active", "new")
            ),
            patch.object(dwork_host, "run_command") as run,
        ):
            with self.assertRaisesRegex(DworkError, "invocation changed"):
                self.driver.stop(self.service, dwork_host.ServiceState("active", "old"))
            run.assert_not_called()

    def test_http_readiness_gates_dependents(self):
        service = HostService(
            "api",
            "systemd-user",
            "api.service",
            "/tmp",
            health_url="http://127.0.0.1:8080",
            timeout=1,
        )
        with (
            patch.object(dwork_host, "driver", return_value=self.driver),
            patch.object(self.driver, "start", return_value=False),
            patch.object(
                self.driver, "inspect", return_value=dwork_host.ServiceState("active", "x")
            ),
            patch.object(dwork_host, "http_status", side_effect=[503, 200]) as http,
            patch.object(dwork_host.time, "sleep"),
        ):
            self.assertFalse(dwork_host.ensure_ready(service))
            self.assertEqual(http.call_count, 2)

    def test_collected_service_failure_points_to_user_journal(self):
        with (
            patch.object(dwork_host, "driver", return_value=self.driver),
            patch.object(self.driver, "start", return_value=True),
            patch.object(self.driver, "inspect", return_value=dwork_host.ServiceState("missing")),
        ):
            with self.assertRaisesRegex(DworkError, r"journalctl --user -u api.service"):
                dwork_host.ensure_ready(self.service)


class HostOwnershipTests(unittest.TestCase):
    def test_registry_version_ownership_reverse_shutdown_and_live_locks(self):
        with (
            tempfile.TemporaryDirectory() as work,
            patch.dict(os.environ, {"XDG_STATE_HOME": work}),
        ):
            root = Path(work)
            location = root / "app"
            location.mkdir()
            location = location.resolve()
            services = (
                HostService("api", "systemd-user", "api.service", str(location)),
                HostService("web", "systemd-user", "web.service", str(location)),
            )
            ws = Workspace("app", location, {}, enabled=False, host_services=services)
            entry = dwork_registry.registration(location, [], [ws], None, "app")
            dwork_registry.registry_path().parent.mkdir()
            dwork_registry.save_registry([entry])
            data = json.loads(dwork_registry.registry_path().read_text())
            self.assertEqual(data["version"], 3)
            self.assertEqual(dwork_registry.read_registry(), [entry])
            self.assertNotIn("command", data["workspaces"][0]["members"][0]["host_services"][0])
            other = dwork_registry.registration(root, [], [ws], None, "other")
            with self.assertRaisesRegex(DworkError, "Host service already registered"):
                dwork_registry.check_ownership([entry], other)
            with patch.object(
                dwork_host, "inspect", return_value=dwork_host.ServiceState("active", "token")
            ):
                plan = dwork_workspaces.plan_shutdown([entry], None, [], set(), task_records=[])
                self.assertEqual(
                    [a.service.unit for a in plan.host_services], ["web.service", "api.service"]
                )
                rows = dwork_status.snapshot([entry], scope="registered")["workspaces"][0][
                    "host_services"
                ]
                self.assertEqual([r["state"] for r in rows], ["active", "active"])
                entry["temporary_locked"] = True
                allowed, _ = dwork_workspaces.recheck_shutdown(plan, [entry], None, set())
                self.assertEqual(allowed.host_services, [])
            dwork_registry.save_registry([])
            self.assertEqual(json.loads(dwork_registry.registry_path().read_text())["version"], 1)

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# Import trusted validation source when running tests in the action checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import validate


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "projects"
        self.root.mkdir()
        self.project = self.root / "app with spaces"
        self.project.mkdir()
        (self.project / "dwork.yml").write_text("version: 1\ncompose:\n  enabled: false\n")
        self.executable = Path(self.temp.name) / "dwork"
        self.executable.touch()

    def test_selects_exact_projects_and_deduplicates(self):
        paths = validate.workspace_directories(self.root, "app with spaces\napp with spaces\n")
        self.assertEqual(paths, [self.project])

    def test_rejects_missing_config_without_parent_fallback(self):
        child = self.project / "child"
        child.mkdir()
        with self.assertRaisesRegex(ValueError, "Expected a regular dwork.yml"):
            validate.workspace_directories(self.root, "app with spaces/child")

    def test_rejects_absolute_traversal_and_control_characters(self):
        for entry in [str(self.project), "../projects", "app\twith spaces", ""]:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                validate.workspace_directories(self.root, entry)

    def test_rejects_directory_symlink_outside_checkout(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (outside / "dwork.yml").touch()
        (self.root / "escape").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "outside the checkout"):
            validate.workspace_directories(self.root, "escape")

    def test_rejects_config_symlink_even_within_checkout(self):
        config = self.project / "dwork.yml"
        config.rename(self.project / "other.yml")
        config.symlink_to(self.project / "other.yml")
        with self.assertRaisesRegex(ValueError, "no symlink"):
            validate.workspace_directories(self.root, "app with spaces")

    def test_rejects_project_executable(self):
        executable = self.project / "dwork"
        executable.touch()
        with self.assertRaisesRegex(ValueError, "executable must not be part"):
            validate.validate(self.root, executable, "app with spaces")

    def test_exact_command_env_and_failure_propagation(self):
        second = self.root / "other"
        second.mkdir()
        (second / "dwork.yml").touch()
        def run(args, **kwargs):
            self.assertEqual(args, [str(self.executable), "validate"])
            self.assertIn(kwargs["cwd"], [self.project, second])
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["timeout"], validate.TIMEOUT)
            self.assertNotIn("GITHUB_TOKEN", kwargs["env"])
            self.assertNotIn("PYTHONPATH", kwargs["env"])
            self.assertNotIn("COMPOSE_FILE", kwargs["env"])
            self.assertTrue(kwargs["env"]["DOCKER_HOST"].endswith("/no-daemon.sock"))
            self.assertEqual(kwargs["env"]["COMPOSE_DISABLE_ENV_FILE"], "1")
            self.assertTrue(Path(kwargs["env"]["HOME"]).is_dir())
            return subprocess.CompletedProcess(
                args, int(kwargs["cwd"] == second), "valid\n", "diagnostic\n"
            )
        buffer = io.StringIO()
        with patch.dict(os.environ, {
            "GITHUB_TOKEN":"secret", "PYTHONPATH":str(self.project), "COMPOSE_FILE":"other.yml",
        }), patch.object(validate.subprocess, "run", side_effect=run) as mock, contextlib.redirect_stdout(buffer):
            self.assertEqual(validate.validate(self.root, self.executable, "app with spaces\nother"), 1)
        self.assertEqual(mock.call_count, 2)
        self.assertIn("1/2 passed", buffer.getvalue())

    def test_raw_diagnostics_disabled_by_default(self):
        buffer = io.StringIO()
        with patch.object(validate.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "hidden content", "private diagnostic")) as mock, contextlib.redirect_stdout(buffer):
            self.assertEqual(validate.validate(self.root, self.executable, self.project.name), 1)
        self.assertEqual(mock.call_args.kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(mock.call_args.kwargs["stderr"], subprocess.DEVNULL)
        self.assertNotIn("hidden content", buffer.getvalue())
        self.assertNotIn("private diagnostic", buffer.getvalue())
        self.assertIn("Validation failed", buffer.getvalue())

    def test_shell_punctuation_is_literal_directory_not_command(self):
        injected = self.root / '$(touch owned);echo "hello"'
        injected.mkdir()
        (injected / "dwork.yml").touch()
        with patch.object(validate.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as mock, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(validate.validate(self.root, self.executable, injected.name), 0)
        self.assertEqual(mock.call_args.kwargs["cwd"], injected)
        self.assertNotIn("shell", mock.call_args.kwargs)
        self.assertFalse((self.root / "owned").exists())

    def test_log_prefix_and_nonprintable_sanitization(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            validate.log_text("::error::bad\n\x1b[31m")
        self.assertEqual(buffer.getvalue(), "dwork | ::error::bad\ndwork | ?[31m\n")

    def test_timeout_is_failure_and_all_projects_processed(self):
        second = self.root / "other"
        second.mkdir()
        (second / "dwork.yml").touch()
        with patch.object(validate.subprocess, "run", side_effect=[
            subprocess.TimeoutExpired(["dwork", "validate"], 120),
            subprocess.CompletedProcess([], 0, "", ""),
        ]) as mock, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(validate.validate(self.root, self.executable, "app with spaces\nother"), 1)
        self.assertEqual(mock.call_count, 2)

    @unittest.skipUnless(os.environ.get("DWORK_TEST_EXECUTABLE"), "requires explicit real CLI")
    def test_real_cli_checks_host_only_without_execution(self):
        marker = self.project / "executed"
        config = self.project / "dwork.yml"
        config.write_text(
            "version: 1\ncompose:\n  enabled: false\n"
            "terminals:\n"
            "  - command: [touch, executed]\n"
            "    cwd: .\n"
        )
        executable = Path(os.environ["DWORK_TEST_EXECUTABLE"])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(validate.validate(self.root, executable, self.project.name, diagnostics=True), 0, buffer.getvalue())
            self.assertFalse(marker.exists())
            config.write_text(config.read_text().replace("cwd: .", "cwd: missing"))
            self.assertEqual(validate.validate(self.root, executable, self.project.name, diagnostics=True), 1, buffer.getvalue())
        self.assertIn("Terminal working directory does not exist", buffer.getvalue())
        self.assertFalse(marker.exists())

    @unittest.skipUnless(os.environ.get("DWORK_TEST_EXECUTABLE"), "requires explicit real CLI")
    def test_real_cli_validates_compose_references_using_only_config(self):
        # Exercise the actual Dwork CLI's invocation and service validation.
        # Model delivery is simulated; a hosted workflow runs actual Docker Compose.
        config = self.project / "dwork.yml"
        compose_file = self.project / "compose.yml"
        compose_file.write_text("services:\n  db:\n    image: postgres:16\n")
        config.write_text(
            "version: 1\ncompose:\n  enabled: true\n"
            "  files: [compose.yml]\n  services: [db]\n"
        )
        fakebin = Path(self.temp.name) / "fakebin"
        fakebin.mkdir()
        docker = fakebin / "docker"
        command_log = Path(self.temp.name) / "docker-log"
        docker.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            f"with open({str(command_log)!r}, 'a') as log:\n"
            "    print(json.dumps(sys.argv[1:]), file=log)\n"
            "if sys.argv[1] != 'compose' or sys.argv[-5:] != ['config', '--no-interpolate', '--no-env-resolution', '--format', 'json']:\n"
            "    sys.exit(99)\n"
            "assert os.environ['DOCKER_HOST'].endswith('/no-daemon.sock')\n"
            "print(json.dumps({'name': 'project', 'services': {'db': {}}}))\n"
        )
        docker.chmod(0o700)
        actual_environment = validate.validator_environment
        def with_test_docker(home):
            env = actual_environment(home)
            env["PATH"] = str(fakebin) + ":" + env["PATH"]
            return env
        executable = Path(os.environ["DWORK_TEST_EXECUTABLE"])
        buffer = io.StringIO()
        with patch.object(validate, "validator_environment", side_effect=with_test_docker), contextlib.redirect_stdout(buffer):
            self.assertEqual(validate.validate(self.root, executable, self.project.name), 0)
            config.write_text(config.read_text().replace("services: [db]", "services: [missing]"))
            self.assertEqual(validate.validate(self.root, executable, self.project.name, diagnostics=True), 1)
        command = ["compose", "-f", str(compose_file), "config", "--no-interpolate", "--no-env-resolution", "--format", "json"]
        self.assertEqual([json.loads(line) for line in command_log.read_text().splitlines()], [command, command])
        self.assertIn("compose.services contains an unknown service", buffer.getvalue())

    @unittest.skipUnless(os.environ.get("DWORK_TEST_EXECUTABLE"), "requires explicit real CLI")
    def test_real_cli_rejects_unknown_yaml_key(self):
        config = self.project / "dwork.yml"
        config.write_text(config.read_text() + "unknown_key: no\n")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(validate.validate(self.root, Path(os.environ["DWORK_TEST_EXECUTABLE"]), self.project.name, diagnostics=True), 1)
        self.assertIn("unknown keys", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()

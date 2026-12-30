"""Integration tests for the real stdio entry point (no real workloads)."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

from dwork_mcp import Dwork, ToolError, run_cli

SERVER = Path(__file__).with_name("server.py")
MODERN_META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
WORKSPACE = {
    "name": "sample",
    "path": "/test/sample",
    "status": "containers",
    "directory_available": True,
    "temporary_locked": False,
    "containers": {"running": 1, "total": 2, "secret": "secret-container"},
    "tasks": {"running": 1, "unresolved": 0, "token": "secret-token"},
    "members": [
        {
            "project": "sample",
            "directory": "/test/sample",
            "enabled": True,
            "services": ["db"],
            "locked": False,
            "protected": False,
            "kept": False,
            "command": ["secret-argv"],
        }
    ],
    "host_services": [
        {
            "name": "api",
            "driver": "systemd-user",
            "unit": "sample-api.service",
            "state": "active",
            "environment": "secret-environment",
        },
    ],
    "target": {"context": "remote", "daemon": "secret-daemon"},
    "extra": "secret-extra",
}
FAKE_CLI = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["DWORK_TEST_LOG"], "a") as log:
    log.write(json.dumps({"args":args, "cwd":os.getcwd(),
                          "frontend":os.getenv("DWORK_FRONTEND_DIR")}) + "\\n")
if args == ["list", "--json"] or args == ["list", "--json", "--metrics"]:
    row = json.loads(os.environ["DWORK_TEST_WORKSPACE"])
    if "--metrics" in args:
        row["container_metrics"] = {"cpu_percent":1.5, "memory_bytes":100,
                                    "sampled_containers":1, "extra":"secret-metric"}
    print(json.dumps({"schema_version":1, "scope":"registered",
                      "docker":{"available":True, "error":"secret-docker-error",
                                "target":{"daemon":"secret-daemon"}},
                      "workspaces":[row]}))
elif args[:3] == ["scan", "--json", "--"]:
    if os.getenv("DWORK_TEST_OUTSIDE"):
        candidate = "/private/secret-outside-root"
    else:
        candidate = str(Path(args[3]) / "candidate")
    print(json.dumps({"schema_version":1, "candidates":[{"path":candidate,"kind":"configured",
                      "extra":"secret-scan"}],"errors":["secret-scan-error"]}))
elif args[0] in ("up", "switch", "down", "lock", "unlock") and args[-1] == "--dry-run":
    if args[0] == "down":
        print("Down plan: 1 container(s), 2 tracked command(s) to stop across registered workspaces.")
        print("Host services to stop: 3")
    elif args[0] not in ("lock", "unlock"):
        prefix = "Switch" if args[0] == "switch" else "Start"
        print(f"{prefix} plan: 1 stop(s), 2 start(s), 3 terminal task(s), 4 browser URL(s).")
        print("Tracked commands to stop: 5")
        print("Host services: 6 stop(s), 7 start/reuse(s).")
    print("  Command if missing: echo secret-plan-command")
    print("Would open terminal: secret-task -> secret-argv")
    print("Would open browser: https://example.invalid/?password=secret-browser-url")
    print("secret-stderr", file=sys.stderr)
else:
    print("secret-unknown-command", file=sys.stderr)
    sys.exit(12)
"""


def request(index, method, params=None):
    value = {"jsonrpc": "2.0", "id": index, "method": method}
    if params is not None:
        value["params"] = params
    return value


def call(index, name, arguments=None, modern=False):
    params = {"name": name, "arguments": arguments or {}}
    if modern:
        params["_meta"] = MODERN_META
    return request(index, "tools/call", params)


class EntryPointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.scan_root = self.root / "scan root"
        self.scan_root.mkdir()
        self.cli = self.root / "fake dwork"
        self.cli.write_text(FAKE_CLI)
        self.cli.chmod(0o700)
        self.log = self.root / "calls.jsonl"
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            DWORK_TEST_LOG=str(self.log),
            DWORK_TEST_WORKSPACE=json.dumps(WORKSPACE),
            DWORK_FRONTEND_DIR="/untrusted",
        )
        entrypoint = os.environ.get("DWORK_MCP_TEST_ENTRYPOINT")
        command = [entrypoint] if entrypoint else [sys.executable, "-B", str(SERVER)]
        self.base = [*command, "--dwork", str(self.cli)]
        self.start = [
            request(
                1,
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            ),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        ]

    def invoke(self, messages, *, legacy=True, roots=True, outside=False):
        command = list(self.base)
        if roots:
            command.extend(["--scan-root", str(self.scan_root)])
        input_messages = (self.start if legacy else []) + messages
        env = dict(self.env)
        if outside:
            env["DWORK_TEST_OUTSIDE"] = "1"
        result = subprocess.run(
            command,
            input="\n".join(map(json.dumps, input_messages)) + "\n",
            text=True,
            capture_output=True,
            env=env,
            timeout=15,
            check=True,
        )
        self.assertEqual(result.stderr, "")
        self.assertNotIn("secret-", result.stdout)
        return {r["id"]: r for r in map(json.loads, result.stdout.splitlines())}

    def calls(self):
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertTrue(
            all(row["cwd"] == str(self.home) and row["frontend"] is None for row in rows)
        )
        return [row["args"] for row in rows]

    def test_legacy_and_modern_discovery_and_listing(self):
        old = self.invoke(
            [
                request(2, "tools/list"),
                call(3, "dwork_list", {"metrics": True}),
                call(4, "dwork_status", {"workspace": "sample"}),
            ]
        )
        self.assertEqual(old[1]["result"]["protocolVersion"], "2025-11-25")
        definitions = old[2]["result"]["tools"]
        self.assertEqual(
            {t["name"] for t in definitions},
            {"dwork_list", "dwork_status", "dwork_scan", "dwork_plan"},
        )
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in definitions))
        row = old[3]["result"]["structuredContent"]["workspaces"][0]
        self.assertEqual(row["container_metrics"]["memory_bytes"], 100)
        self.assertEqual(old[4]["result"]["structuredContent"]["workspace"]["name"], "sample")
        modern = self.invoke(
            [
                request(5, "server/discover", {"_meta": MODERN_META}),
                request(6, "tools/list", {"_meta": MODERN_META}),
                call(7, "dwork_list", modern=True),
            ],
            legacy=False,
        )
        self.assertIn("2026-07-28", modern[5]["result"]["supportedVersions"])
        self.assertEqual(modern[6]["result"]["resultType"], "complete")
        self.assertEqual(modern[7]["result"]["resultType"], "complete")
        self.assertEqual(
            self.calls(), [["list", "--json", "--metrics"], ["list", "--json"], ["list", "--json"]]
        )

    def test_plans_never_execute_and_redact_sensitive_output(self):
        messages = [
            call(i + 2, "dwork_plan", {"workspace": "sample", "action": action})
            for i, action in enumerate(("start", "switch", "stop", "lock", "unlock"))
        ]
        replies = self.invoke(messages)
        start = replies[2]["result"]["structuredContent"]
        self.assertEqual(start["summary"]["host_services_to_start_or_reuse"], 7)
        self.assertEqual(start["summary"]["terminal_tasks"], 3)
        self.assertEqual(
            shlex.split(start["terminal_command"]),
            [str(self.cli), "up", "sample", "--confirm-plan"],
        )
        stop = replies[4]["result"]["structuredContent"]
        self.assertEqual(stop["summary"]["host_services_to_stop"], 3)
        self.assertEqual(start["execution"], "manual_terminal_only")
        observed = self.calls()
        self.assertEqual(
            observed,
            [
                ["list", "--json"],
                ["up", "sample", "--confirm-plan", "--dry-run"],
                ["list", "--json"],
                ["switch", "sample", "--confirm-plan", "--dry-run"],
                ["list", "--json"],
                ["down", "sample", "--dry-run"],
                ["list", "--json"],
                ["lock", "sample", "--dry-run"],
                ["list", "--json"],
                ["unlock", "sample", "--dry-run"],
            ],
        )

    def test_invalid_args_and_unknown_names_fail_before_action(self):
        requests = [
            call(2, "dwork_plan", {"workspace": "--group", "action": "stop"}),
            call(3, "dwork_plan", {"workspace": "", "action": "stop"}),
            call(4, "dwork_plan", {"workspace": "sample;echo", "action": "switch"}),
            call(5, "dwork_plan", {"workspace": "sample", "action": "run"}),
            call(6, "dwork_plan", {"workspace": "sample", "action": "start", "approve": True}),
            call(7, "dwork_plan", {"workspace": "sample", "action": "start", "cwd": "/"}),
            call(8, "dwork_status", {"workspace": "sample", "env": {}}),
            call(9, "dwork_list", {"metrics": 1}),
            call(10, "dwork_scan", {"roots": ["/"]}),
            call(11, "dwork_plan", {"workspace": "missing", "action": "stop"}),
            call(12, "dwork_status", {"workspace": "missing"}),
            call(13, "dwork_start", {"workspace": "sample"}),
        ]
        data = self.invoke(requests)
        self.assertTrue(all(data[i]["result"]["isError"] for i in range(2, 13)))
        self.assertEqual(data[13]["error"]["code"], -32602)
        self.assertEqual(self.calls(), [["list", "--json"], ["list", "--json"]])

    def test_scan_root_scope_and_disabled_default(self):
        data = self.invoke([call(2, "dwork_scan")], roots=False)
        self.assertTrue(data[2]["result"]["isError"])
        self.assertEqual(self.calls(), [])
        data = self.invoke([call(2, "dwork_scan")])
        result = data[2]["result"]["structuredContent"]
        self.assertEqual(
            result["candidates"],
            [{"path": str(self.scan_root / "candidate"), "kind": "configured"}],
        )
        self.assertEqual(result["error_count"], 1)
        self.assertEqual(self.calls(), [["scan", "--json", "--", str(self.scan_root)]])
        outside = self.invoke([call(3, "dwork_scan")], outside=True)
        self.assertTrue(outside[3]["result"]["isError"])

    def test_uninitialized_and_notification_no_cli_calls(self):
        response = self.invoke([call(2, "dwork_list")], legacy=False)
        self.assertEqual(response[2]["error"]["code"], -32600)
        event = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "dwork_list"}}
        response = self.invoke([event, request(2, "ping")])
        self.assertEqual(response[2]["result"], {})
        self.assertEqual(self.calls(), [])

    def test_version_mismatch_and_old_client(self):
        unsupported = dict(MODERN_META, **{"io.modelcontextprotocol/protocolVersion": "1900-01-01"})
        reply = self.invoke([request(2, "tools/list", {"_meta": unsupported})], legacy=False)
        self.assertEqual(reply[2]["error"]["code"], -32022)
        init = list(self.start)
        init[0]["params"]["protocolVersion"] = "2024-11-05"
        reply = self.invoke([*init, request(2, "tools/list"), call(3, "dwork_list")], legacy=False)
        self.assertNotIn("annotations", reply[2]["result"]["tools"][0])
        self.assertNotIn("structuredContent", reply[3]["result"])

    def test_scan_configured_root_replaced_by_symlink(self):
        roots = (self.scan_root,)
        self.scan_root.rmdir()
        self.scan_root.symlink_to(self.home, target_is_directory=True)
        dwork = Dwork(self.cli, roots, self.home)
        with self.assertRaisesRegex(ToolError, "root changed"):
            dwork.call("dwork_scan", {})
        self.assertEqual(self.calls(), [])

    def test_process_timeout_and_output_limit(self):
        with self.assertRaisesRegex(ToolError, "timed out"):
            run_cli(
                Path(sys.executable), ["-c", "import time; time.sleep(60)"], self.root, timeout=0.1
            )
        with self.assertRaisesRegex(ToolError, "size limit"):
            run_cli(Path(sys.executable), ["-c", "print('x' * 2000000)"], self.root, timeout=4)


if __name__ == "__main__":
    unittest.main()

"""Exercise the agent manifests and exported bundles without a client login."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile

import package

ROOT = package.ROOT


class AgentPackageTests(unittest.TestCase):
    def test_marketplace_sources(self):
        for path in (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"):
            data = package.read_json(path)
            self.assertEqual(data["name"], "hayyaun-dwork")
            self.assertEqual(len(data["plugins"]), 1)
            entry = data["plugins"][0]
            self.assertEqual(entry["name"], "dwork")
            source = entry["source"]
            if isinstance(source, dict):
                self.assertEqual(source["source"], "local")
                source = source["path"]
            self.assertEqual((ROOT / source).resolve(), ROOT)
        self.assertFalse((ROOT / ".mcp.json").exists(),
                         "Do not auto-configure MCP merely by opening the checkout")

    def test_bundle_layout_and_reproducibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            kinds = ("claude-local", "claude-skill-only", "openai-desktop",
                     "openai-skill-only")
            for kind in kinds:
                with self.subTest(kind=kind):
                    zip_path = package.build(kind, output)
                    previous = zip_path.read_bytes()
                    self.assertEqual(package.build(kind, output).read_bytes(), previous)
                    with zipfile.ZipFile(zip_path) as archive:
                        names = archive.namelist()
                        self.assertEqual(len(names), len(set(names)))
                        for name in names:
                            self.assertFalse(Path(name).is_absolute())
                            self.assertNotIn("..", Path(name).parts)
                        self.assertEqual(archive.read("skills/dwork/SKILL.md"),
                                         package.source("skills/dwork/SKILL.md"))
                        self.assertIn("skills/dwork/references/configuration.md", names)
                        if kind.startswith("claude"):
                            manifest = json.loads(archive.read(".claude-plugin/plugin.json"))
                        else:
                            manifest = json.loads(archive.read("plugin.json"))
                            self.assertTrue(manifest["extensions"]["com.openai"]
                                            ["requires_local_executor"])
                            self.assertIn("assets/dwork.png", names)
                        self.assertEqual(manifest["name"], "dwork")
                        if kind.endswith("skill-only"):
                            self.assertNotIn("mcpServers", manifest)
                            self.assertNotIn("mcp.json", names)
                            self.assertFalse(any(n.startswith("server/") for n in names))
                        else:
                            self.assertIn("server/server.py", names)
                            self.assertIn("server/dwork_mcp.py", names)

    def test_stdio_entry_points_with_real_cli(self):
        # Exercise the exact launch arguments from both source manifests and
        # both full archives. Only this private temporary registry is visible.
        with tempfile.TemporaryDirectory(prefix="dwork agent test ") as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            state = root / "state"
            binary = root / "bin"
            binary.mkdir()
            cli = binary / "dwork"
            cli.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) + " -B "
                           + shlex.quote(str(ROOT / "lib/dwork.py")) + ' "$@"\n')
            cli.chmod(0o700)
            project = root / "sample"
            project.mkdir()
            (project / "dwork.yml").write_text("version: 1\ncompose:\n  enabled: false\n")
            env = dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(state),
                       PATH=str(binary) + os.pathsep + os.environ["PATH"],
                       DWORK_FRONTEND_DIR="/untrusted-do-not-use")
            env.pop("DOCKER_HOST", None)
            subprocess.run([str(cli), "register", "sample"], cwd=project,
                           env=env, check=True, capture_output=True, timeout=15)
            registry = state / "dwork/workspaces.json"
            before = registry.read_bytes()
            mcp = binary / "dwork-mcp"
            mcp.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) + " -B "
                           + shlex.quote(str(ROOT / "integrations/mcp/server.py")) + ' "$@"\n')
            mcp.chmod(0o700)
            entries = [
                (ROOT, package.read_json(".claude-plugin/plugin.json")["mcpServers"]["dwork"]),
                (ROOT, package.read_json("integrations/agents/codex.mcp.json")
                 ["mcpServers"]["dwork"]),
            ]
            for kind in ("claude-local", "openai-desktop"):
                dest = root / kind
                with zipfile.ZipFile(package.build(kind, root)) as archive:
                    archive.extractall(dest)
                config = (json.loads((dest / ".claude-plugin/plugin.json").read_text())
                          if kind.startswith("claude")
                          else json.loads((dest / "mcp.json").read_text()))
                entries.append((dest, config["mcpServers"]["dwork"]))

            for dest, config in entries:
                with self.subTest(dest=dest, args=config["args"]):
                    self.assertIn(config["command"], ("python3", "dwork-mcp"))
                    args = [arg.replace("${CLAUDE_PLUGIN_ROOT}", str(dest))
                            .replace("${PLUGIN_ROOT}", str(dest)) for arg in config["args"]]
                    messages = [
                        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                                    "clientInfo": {"name": "dwork-test", "version": "1"}}},
                        {"jsonrpc": "2.0", "method": "notifications/initialized"},
                        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                         "params": {"name": "dwork_list", "arguments": {}}},
                        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                         "params": {"name": "dwork_plan",
                                    "arguments": {"workspace": "sample", "action": "switch"}}},
                    ]
                    result = subprocess.run([config["command"], *args], env=env,
                                            input="\n".join(map(json.dumps, messages)) + "\n",
                                            text=True, capture_output=True, check=True, timeout=20)
                    self.assertEqual(result.stderr, "")
                    replies = {row["id"]: row for row in map(json.loads, result.stdout.splitlines())}
                    self.assertEqual(set(replies), {1, 2, 3, 4})
                    tools = replies[2]["result"]["tools"]
                    self.assertEqual({t["name"] for t in tools},
                                     {"dwork_list", "dwork_status", "dwork_scan", "dwork_plan"})
                    for index in (3, 4):
                        self.assertNotIn("error", replies[index])
                        self.assertFalse(replies[index]["result"].get("isError", False),
                                         replies[index])
                    self.assertIn("sample", json.dumps(replies[3]))
                    self.assertIn("--confirm-plan", json.dumps(replies[4]))
                    self.assertEqual(registry.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

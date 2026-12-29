"""Local frontend transport, optional metrics, and selected scan registration."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import dwork_common
import dwork_status


class FrontendTests(unittest.TestCase):
    def test_exact_consent_token_only(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            result = []
            thread = threading.Thread(
                target=lambda: result.append(
                    dwork_common._frontend_confirm("Review?", work, timeout=2)
                )
            )
            thread.start()
            for _ in range(100):
                if (root / "prompt.json").exists():
                    break
                time.sleep(0.01)
            request = json.loads((root / "prompt.json").read_text())
            self.assertTrue(request["pending"])
            dwork_common._atomic_json(root / "reply.json", {"id": "stale", "approve": True})
            time.sleep(0.2)
            self.assertTrue(thread.is_alive())
            dwork_common._atomic_json(root / "reply.json", {"id": request["id"], "approve": False})
            thread.join(3)
            self.assertEqual(result, [False])
            self.assertFalse(json.loads((root / "prompt.json").read_text())["pending"])

    def test_frontend_timeout_denies(self):
        with tempfile.TemporaryDirectory() as work:
            self.assertFalse(dwork_common._frontend_confirm("Review?", work, timeout=0.01))

    def test_metrics_use_exact_owned_identifiers_and_first_memory_value(self):
        output = "\n".join(
            json.dumps(x)
            for x in (
                {"ID": "a", "CPUPerc": "2.10%", "MemUsage": "1.5MiB / 4GiB"},
                {"ID": "other", "CPUPerc": "40%", "MemUsage": "3GiB / 4GiB"},
            )
        )
        with patch.object(dwork_status.dwork_docker, "docker", return_value=output) as docker:
            sample = dwork_status._container_metrics({"a", "b"})
            self.assertEqual(sample, {"a": (2.1, 1572864)})
            self.assertEqual(docker.call_args.args[-2:], ("a", "b"))

    def test_scan_json_then_add_only_selected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ("alpha", "beta"):
                path = root / name
                path.mkdir()
                (path / "dwork.yml").write_text(
                    f"version: 1\nname: {name}\ncompose: {{enabled: false}}\n"
                )
            env = dict(os.environ, XDG_STATE_HOME=str(root / "state"))

            def run(*args):
                return subprocess.check_output(
                    [sys.executable, "-B", str(LIB / "dwork.py"), *args], env=env, text=True
                )

            candidates = json.loads(run("scan", str(root), "--json"))["candidates"]
            self.assertEqual({Path(row["path"]).name for row in candidates}, {"alpha", "beta"})
            self.assertEqual(json.loads(run("list", "--json"))["workspaces"], [])
            run("scan", "--add", str(root / "alpha"))
            self.assertEqual(
                [
                    row["name"]
                    for row in json.loads(run("list", "--json", "--metrics"))["workspaces"]
                ],
                ["alpha"],
            )
            self.assertEqual(
                [
                    Path(row["path"]).name
                    for row in json.loads(run("scan", str(root), "--json"))["candidates"]
                ],
                ["beta"],
            )

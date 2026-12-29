"""The independent Noctalia adapter's public v1 behavior; no real Docker or registry."""

import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import time
import unittest
import uuid

BRIDGE = Path(__file__).resolve().parents[1] / "integrations/noctalia/dwork/bridge.py"


@unittest.skipUnless(sys.platform == "linux", "Noctalia IPC is Linux-specific")
class NoctaliaBridgeTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.bin = self.root / "bin"
        self.home = self.root / "home"
        self.runtime = self.root / "runtime"
        for path in (self.bin, self.home, self.runtime):
            path.mkdir()
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "PATH": str(self.bin),
            "TEST_LOG": str(self.root / "calls"),
        }
        cli = self.bin / "dwork"
        cli.write_text(
            f"#!{sys.executable}\n"
            + """import json, os, pathlib, sys, time
args = sys.argv[1:]
if args == ['--version']:
 print('dwork 0.7.0'); sys.exit(0)
with open(os.environ['TEST_LOG'],'a') as f: f.write(json.dumps(args)+'\\n')
if args[:2] == ['list','--json']:
 print(json.dumps({'schema_version':1,'scope':'registered','docker':{'available':True},'workspaces':[{'name':'app','path':'/app','status':'containers','directory_available':True,'temporary_locked':False,'target':None,'containers':{'running':1,'total':2,'future_secret':'omit'},'tasks':{'running':0,'unresolved':0},'members':[],'future_field':'omit'}]})); sys.exit(0)
if args[:2] == ['scan','--json']:
 print(json.dumps({'schema_version':1,'candidates':[{'path':'/app','kind':'configured','extra':'omit'}],'errors':[]})); sys.exit(0)
if args[0] == 'up':
 p=pathlib.Path(os.environ['DWORK_FRONTEND_DIR']); token='a'*32
 (p/'prompt.json').write_text(json.dumps({'id':token,'prompt':'Apply the plan?','pending':True}))
 for n in range(200):
  try:
   answer=json.loads((p/'reply.json').read_text())
   if answer.get('id')==token:
    print('Applied' if answer.get('approve') else 'Cancelled'); sys.exit(0)
  except (OSError,ValueError): pass
  time.sleep(0.025)
 sys.exit(2)
"""
        )
        cli.chmod(0o700)

    def request(self, method, params=None, *, version=1, key=None):
        return {
            "version": version,
            "id": key or uuid.uuid4().hex,
            "method": method,
            "params": {} if params is None else params,
        }

    def run_bridge(self, req, external=None):
        args = [
            sys.executable,
            "-B",
            str(BRIDGE),
            "local" if external is None else "external",
            json.dumps(req),
        ]
        if external is not None:
            args.append("true" if external else "false")
        result = subprocess.run(args, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        if external is None:
            return json.loads(result.stdout)
        path = self.runtime / "hayyaun-dwork-ipc-v1" / (req["id"] + ".json")
        return json.loads(path.read_text())

    def test_idle_operation_and_capabilities_are_read_only(self):
        self.assertEqual(
            self.run_bridge(self.request("operation.status"))["result"], {"running": False}
        )
        result = self.run_bridge(self.request("capabilities", []))["result"]
        self.assertTrue(result["available"])
        self.assertEqual(result["plugin"], "hayyaun/dwork")
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_optional_external_contract_disabled_by_default(self):
        req = self.request("workspaces.list")
        response = self.run_bridge(req, external=False)
        self.assertFalse(response["ok"])
        self.assertEqual(response["error"]["code"], "disabled")
        self.assertFalse((self.root / "calls").exists())
        capability = self.run_bridge(self.request("capabilities"), external=False)
        self.assertFalse(capability["result"]["external_enabled"])

    def test_versioned_projection_and_correlated_response(self):
        req = self.request("workspaces.list", {"metrics": True})
        response = self.run_bridge(req, external=True)
        self.assertEqual(response["id"], req["id"])
        self.assertEqual(response["version"], 1)
        row = response["result"]["workspaces"][0]
        self.assertNotIn("future_field", row)
        self.assertEqual(row["containers"], {"running": 1, "total": 2})
        self.assertEqual(self.run_bridge(req, external=True), response)
        self.assertEqual(
            (self.root / "calls").read_text().splitlines(), ['["list", "--json", "--metrics"]']
        )
        self.assertEqual(list((self.runtime / "hayyaun-dwork-ipc-v1").glob("*.claim")), [])
        bad = self.run_bridge(self.request("workspaces.list", version=2), external=True)
        self.assertEqual(bad["error"]["code"], "unsupported_version")

    def test_scan_and_explicit_registration(self):
        result = self.run_bridge(self.request("workspaces.scan", {"roots": ["/app"]}))["result"]
        self.assertEqual(result["candidates"], [{"path": "/app", "kind": "configured"}])
        bad = self.run_bridge(
            self.request("workspaces.add", {"path": str(self.root), "confirmed": False})
        )
        self.assertEqual(bad["error"]["code"], "confirmation_required")
        req = self.request("workspaces.add", {"path": str(self.root), "confirmed": True})
        first = self.run_bridge(req, external=True)
        self.assertTrue(first["ok"])
        self.assertEqual(self.run_bridge(req, external=True), first)
        self.assertEqual(
            len([s for s in (self.root / "calls").read_text().splitlines() if '"--add"' in s]), 1
        )

    def test_live_operation_requires_fresh_prompt_and_rejects_stale_answers(self):
        bad = self.run_bridge(
            self.request(
                "operation.start", {"action": "start", "workspace": "app", "confirmed": False}
            )
        )
        self.assertEqual(bad["error"]["code"], "confirmation_required")
        state = self.run_bridge(
            self.request(
                "operation.start", {"action": "start", "workspace": "app", "confirmed": True}
            )
        )["result"]
        self.assertEqual(state["action"], "start")
        for _ in range(30):
            state = self.run_bridge(self.request("operation.status"))["result"]
            if state.get("prompt"):
                break
            time.sleep(0.03)
        self.assertTrue(state["running"])
        stale = self.run_bridge(
            self.request(
                "operation.answer",
                {"operation_id": state["id"], "prompt_id": "b" * 32, "approve": True},
            )
        )
        self.assertFalse(stale["ok"])
        answer = self.run_bridge(
            self.request(
                "operation.answer",
                {"operation_id": state["id"], "prompt_id": state["prompt"]["id"], "approve": False},
            )
        )
        self.assertTrue(answer["ok"])
        for _ in range(30):
            state = self.run_bridge(self.request("operation.status"))["result"]
            if not state["running"]:
                break
            time.sleep(0.03)
        self.assertFalse(state["running"])
        self.assertEqual(state["exit_code"], 0)
        self.assertIn("Cancelled", state["output"])
        self.assertIn('["up", "app", "--confirm-plan"]', (self.root / "calls").read_text())


class ReferenceClientTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("luajit"), "LuaJIT optional client test runner")
    def test_reference_client_validates_response_and_times_out(self):
        client_path = BRIDGE.parent / "examples/client.luau"
        lua = r"""
local mode, now, callbacks, reads = "ok",0,0,0
local id="0123456789abcdef0123456789abcdef"
local response={version=1,id=id,ok=true,result={available=true}}
noctalia={
 getenv=function() return "/run/user/1000" end,
 nowMs=function() return now end,
 fileExists=function() return mode~="timeout" end,
 removeFile=function() return true end,
 json={encode=function(req) assert(req.id==id and req.version==1);return "payload" end,decode=function() return response end},
 readFileAsync=function(path,cb) reads=reads+1;if path=="/proc/sys/kernel/random/uuid" then cb("01234567-89ab-cdef-0123-456789abcdef\n") else cb("response") end;return true end,
 runAsync=function(args,cb) assert(args[1]=="noctalia" and args[3]=="plugin" and args[4]=="hayyaun/dwork:service");cb({exitCode=mode=="absent" and 1 or 0});return true end,
}
local client=assert(loadfile(arg[1]))()
local function callback(result,err)
 callbacks=callbacks+1
 if mode=="ok" then assert(result.available and not err)
 elseif mode=="absent" then assert(err.code=="unavailable")
 elseif mode=="invalid" then assert(err.code=="invalid_response")
 else assert(err.code=="timeout") end
end
assert(client.request("capabilities",{},callback));assert(callbacks==1)
mode="absent"; client.request("capabilities",{},callback);assert(callbacks==2)
mode="invalid";response.id="wrong";client.request("capabilities",{},callback);assert(callbacks==3)
mode="timeout";client.request("capabilities",{},callback);assert(callbacks==3)
now=36000;client.tick();assert(callbacks==4)
local before=reads;client.tick();assert(reads==before)
"""
        result = subprocess.run(
            ["luajit", "-", str(client_path)], input=lua, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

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

    def test_malformed_or_oversized_requests_fail_without_reparsing_or_side_effects(self):
        cases = (
            ("{broken", "Invalid JSON request"),
            ("[" * 1500 + "0" + "]" * 1499, "Invalid JSON request"),
            (
                json.dumps(self.request("capabilities", {"padding": "x" * 9000})),
                "Request exceeds size limit",
            ),
            ("[]", "Request must be an object"),
            (json.dumps(self.request("capabilities", key="not-a-valid-id")), "Invalid request ID"),
        )
        for mode, flags in (("local", []), ("external", ["true"])):
            for raw, message in cases:
                with self.subTest(mode=mode, message=message):
                    result = subprocess.run(
                        [sys.executable, "-B", str(BRIDGE), mode, raw, *flags],
                        env=self.env,
                        text=True,
                        capture_output=True,
                        timeout=15,
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(json.loads(result.stderr), {"error": message})
        self.assertFalse((self.root / "calls").exists())
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_invalid_operation_state_is_an_explicit_failure(self):
        root = self.runtime / "hayyaun-dwork-noctalia"
        root.mkdir(mode=0o700)
        key = uuid.uuid4().hex
        session = root / key
        session.mkdir(mode=0o700)
        (root / "current.json").write_text(json.dumps({"id": key}))
        for raw in (
            '["invalid"]',
            "false",
            "{broken",
            "[" * 1500 + "]" * 1500,
            json.dumps({"id": key, "running": "true"}),
            json.dumps({"id": "b" * 32, "running": True}),
        ):
            with self.subTest(raw=raw[:20]):
                (session / "state.json").write_text(raw)
                state = self.run_bridge(self.request("operation.status"))["result"]
                self.assertFalse(state["running"])
                self.assertEqual(state["exit_code"], 1)
                self.assertEqual(state["error"], "Operation state missing or invalid")
        self.assertFalse((self.root / "calls").exists())

    def test_malformed_prompt_is_never_actionable_and_corrupt_reply_can_recover(self):
        import fcntl

        root = self.runtime / "hayyaun-dwork-noctalia"
        root.mkdir(mode=0o700)
        key = uuid.uuid4().hex
        token = uuid.uuid4().hex
        session = root / key
        session.mkdir(mode=0o700)
        (root / "current.json").write_text(json.dumps({"id": key}))
        (session / "state.json").write_text(json.dumps({"id": key, "running": True}))
        with (root / "operation.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for raw in (
                '["invalid"]',
                json.dumps({"pending": True}),
                json.dumps({"pending": True, "id": token, "prompt": []}),
            ):
                with self.subTest(raw=raw):
                    (session / "prompt.json").write_text(raw)
                    state = self.run_bridge(self.request("operation.status"))["result"]
                    self.assertTrue(state["running"])
                    self.assertNotIn("prompt", state)
                    response = self.run_bridge(
                        self.request(
                            "operation.answer",
                            {"operation_id": key, "prompt_id": token, "approve": True},
                        )
                    )
                    self.assertFalse(response["ok"])
                    self.assertFalse((session / "reply.json").exists())
            prompt = {"pending": True, "id": token, "prompt": "Please confirm"}
            (session / "prompt.json").write_text(json.dumps(prompt))
            (session / "reply.json").write_text("[]")
            state = self.run_bridge(self.request("operation.status"))["result"]
            self.assertEqual(state["prompt"], prompt)
            self.assertFalse((self.root / "calls").exists())

    def test_invalid_correlated_requests_return_original_errors(self):
        for external in (None, True):
            for req, code in (
                (self.request("UNKNOWN"), "unknown_method"),
                (self.request("capabilities", version=2), "unsupported_version"),
                (self.request("capabilities", [1]), "invalid_request"),
                (self.request("capabilities") | {"unexpected": True}, "invalid_request"),
            ):
                with self.subTest(external=external, code=code):
                    response = self.run_bridge(req, external)
                    self.assertEqual(response["id"], req["id"])
                    self.assertFalse(response["ok"])
                    self.assertEqual(response["error"]["code"], code)
        self.assertFalse((self.root / "calls").exists())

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


class PanelBehaviorTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("luajit"), "LuaJIT optional panel test runner")
    def test_cached_list_metrics_search_and_recovery_from_invalid_operation(self):
        panel_path = BRIDGE.parent / "panel.luau"
        lua = r"""
local queue, tree = {}, nil
local function row(name,running)
 return {name=name,path="/projects/"..name,status="containers",directory_available=true,
  containers={running=running,total=1},tasks={running=0},members={}}
end
local cache={row("cached",0)}
noctalia={
 tr=function(k) return k end,
 pluginDir=function() return "/plugin" end,
 commandExists=function() return true end,
 nowMs=function() return 1000 end,
 json={encode=function(req) return req end,decode=function(response) return response end},
 runAsync=function(args,cb)
  assert(args[4]=="local")
  queue[#queue+1]={request=args[5],callback=cb}
  return true
 end,
 fileExists=function() return false end,
 state={get=function() return cache end,set=function(_,value)cache=value end,watch=function()end},
 setUpdateInterval=function()end,
}
ui=setmetatable({}, {__index=function(_,kind)
 return function(props,children) return {kind=kind,props=props,children=children or {}} end
end})
panel={render=function(root) tree=root end,close=function()end}
local function find(node,kind,field,value)
 if node.kind==kind and node.props[field]==value then return node end
 for _,child in ipairs(node.children) do
  local found=find(child,kind,field,value)
  if found then return found end
 end
end
local function take(method)
 for i,job in ipairs(queue) do
  if job.request.method==method then table.remove(queue,i);return job end
 end
 error("Missing request "..method)
end
local function ok(job,result)
 job.callback({exitCode=0,stdout={version=1,id=job.request.id,ok=true,result=result}})
end
assert(loadfile(arg[1]))()
onOpen("sample")
assert(#queue==0 and tree.props.fill==nil)
assert(find(tree,"label","text","InShopa") and find(tree,"image","path","/plugin/assets/sample/inshopa.png"))
assert(find(tree,"label","text","Ekipma") and find(tree,"image","path","/plugin/assets/sample/ekipma.png"))
assert(find(tree,"label","text","Social Puppy") and find(tree,"image","path","/plugin/assets/sample/social-puppy.png"))
assert(find(tree,"label","text","Tactic") and find(tree,"image","path","/plugin/assets/sample/tactic.png"))
onSearch("ekipma")
assert(not find(tree,"label","text","InShopa") and find(tree,"label","text","Ekipma"))
onClose()
onOpen()
assert(find(tree,"label","text","cached")) -- immediate cached content
local inventory=take("workspaces.list")
assert(inventory.request.params.metrics==nil)
ok(inventory,{workspaces={row("real",1)}})
assert(find(tree,"label","text","real")) -- no waiting on metrics
local metrics=take("workspaces.list")
assert(metrics.request.params.metrics==true)
local measured=row("real",1)
measured.container_metrics={sampled_containers=1,cpu_percent=2,memory_bytes=1048576}
ok(metrics,{workspaces={measured}})
assert(find(tree,"label","text","CPU 2.0% · RAM 1.0 MiB"))
local id="a"
ok(take("operation.status"),{id=id,running=true,name="real",action="start"})
local poll=take("operation.status")
assert(poll.request.params.wait==true)
ok(poll,{running=false,exit_code=1,error="Operation state missing or invalid"})
assert(find(tree,"label","text","Operation state missing or invalid"))
local back=find(tree,"button","text","panel.back")
assert(back and back.props.enabled~=false)
back.props.onClick()
assert(find(tree,"label","text","real"))
local refresh=take("workspaces.list")
refresh.callback({exitCode=0,stdout={version=1,id=refresh.request.id,ok="true",result={workspaces={row("bad",0)}}}})
assert(find(tree,"label","text","panel.unavailable") and not find(tree,"label","text","bad"))
onClose()
"""
        result = subprocess.run(
            ["luajit", "-", str(panel_path)], input=lua, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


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
 readFileAsync=function(path,cb) reads=reads+1;assert(path~="/proc/sys/kernel/random/uuid");cb("response");return true end,
 runAsync=function(args,cb) if args[1]=="cat" then assert(args[2]=="/proc/sys/kernel/random/uuid");cb({exitCode=0,stdout="01234567-89ab-cdef-0123-456789abcdef\n"});return true end;assert(args[1]=="noctalia" and args[3]=="plugin" and args[4]=="hayyaun/dwork:service");cb({exitCode=mode=="absent" and 1 or 0});return true end,
}
local client=assert(loadfile(arg[1]))()
local function callback(result,err)
 callbacks=callbacks+1
 if mode=="ok" then assert(result.available and not err)
 elseif mode=="absent" then assert(err.code=="unavailable")
 elseif mode=="invalid" then assert(err.code=="invalid_response")
 else assert(err.code=="timeout") end
end
assert(client.request("capabilities",{},callback));assert(callbacks==1 and not client.busy())
mode="absent"; client.request("capabilities",{},callback);assert(callbacks==2)
mode="invalid";response.id="wrong";client.request("capabilities",{},callback);assert(callbacks==3)
mode="timeout";client.request("capabilities",{},callback);assert(callbacks==3 and client.busy())
now=36000;client.tick();assert(callbacks==4 and not client.busy())
local before=reads;client.tick();assert(reads==before)
"""
        result = subprocess.run(
            ["luajit", "-", str(client_path)], input=lua, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

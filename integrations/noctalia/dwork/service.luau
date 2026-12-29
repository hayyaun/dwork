--!nonstrict
-- Noctalia IPC dispatch is one-way; bridge.py writes a private correlated JSON reply.
-- No background polling, sockets, or idle Python processes.
local changes = 0
function onIpc(event, payload)
  if event ~= "v1" or type(payload) ~= "string" or #payload > 8192 then return end
  local dir = noctalia.pluginDir()
  if not dir or not noctalia.commandExists("python3") then return end
  local enabled = noctalia.getConfig("external_ipc") == true
  local decodedOk, decoded = pcall(noctalia.json.decode,payload)
  local method = decodedOk and type(decoded)=="table" and decoded.method or nil
  noctalia.runAsync({"python3", "-B", dir .. "/bridge.py", "external", payload, enabled and "true" or "false"}, function(result)
    if not result or result.exitCode ~= 0 then noctalia.log("Dwork IPC request could not be served"); return end
    -- Refresh our own panel when another plugin has requested a mutation.
    if enabled and (method=="operation.start" or method=="operation.answer" or method=="workspaces.add") then
      changes += 1
      noctalia.state.set("ipc_change",{method=method,nonce=changes,at=noctalia.nowMs()})
    end
  end, 45000)
end

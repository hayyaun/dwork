--!nonstrict
-- Reference client for other Noctalia plugins. No Python or Dwork invocation.
-- Call request(method, params, cb); drive tick() from your existing update().
-- Panel entries must opt into ticks using panel.setWantsSecondTicks(true).
-- Callbacks receive (result, error), where error is {code, message} or nil.
local client = {}
local pending = {}
local outstanding = 0
local limit = 8
local timeoutMs = 35000
local function errorValue(code, message) return {code=code,message=message} end
local function settle(id, result, err)
  local job = pending[id]
  if not job then return end
  pending[id] = nil
  outstanding = outstanding - 1
  job.callback(result, err)
end

function client.request(method, params, callback)
  local runtime = noctalia.getenv("XDG_RUNTIME_DIR")
  if type(runtime)~="string" or runtime:sub(1,1)~="/" then callback(nil,errorValue("runtime_unavailable","XDG_RUNTIME_DIR unavailable")); return false end
  if outstanding>=limit then callback(nil,errorValue("busy","Too many pending requests")); return false end
  outstanding = outstanding+1
  -- procfs reports size zero; use cat to read its kernel-generated UUID.
  local accepted = noctalia.runAsync({"cat", "/proc/sys/kernel/random/uuid"},function(res)
    local raw = res and res.exitCode == 0 and res.stdout
    local id = type(raw)=="string" and raw:gsub("[%s%-]","") or ""
    if #id~=32 or not id:match("^[a-f0-9]+$") or pending[id] then
      outstanding=outstanding-1; callback(nil,errorValue("request_id","Could not generate request ID")); return
    end
    local payload = noctalia.json.encode({version=1,id=id,method=method,params=params or {}})
    if type(payload)~="string" then outstanding=outstanding-1; callback(nil,errorValue("invalid_request","Could not encode request")); return end
    pending[id]={callback=callback,path=runtime.."/hayyaun-dwork-ipc-v1/"..id..".json",deadline=noctalia.nowMs()+timeoutMs,dispatched=false,reading=false}
    local launched = noctalia.runAsync({"noctalia","msg","plugin","hayyaun/dwork:service","all","v1",payload},function(res)
      local job=pending[id]; if not job then return end
      if not res or res.exitCode~=0 then settle(id,nil,errorValue("unavailable","Dwork plugin is not available")); return end
      job.dispatched=true
      client.tick()
    end,5000)
    if not launched then settle(id,nil,errorValue("busy","Could not dispatch Dwork request")) end
  end,5000)
  if not accepted then outstanding=outstanding-1; callback(nil,errorValue("busy","Could not read request ID")); return false end
  return true
end

function client.tick()
  local now=noctalia.nowMs()
  -- Iterate over a stable key list: a callback can queue another request.
  local keys={}
  for id in pairs(pending) do table.insert(keys,id) end
  for _,id in ipairs(keys) do
    local job=pending[id]
    if job then
      if now>=job.deadline then settle(id,nil,errorValue("timeout","Dwork response timed out; inspect status before retrying mutations"))
      elseif job.dispatched and not job.reading and noctalia.fileExists(job.path) then
        job.reading=true
        local accepted=noctalia.readFileAsync(job.path,function(raw,_err)
          local current=pending[id]; if not current then return end
          local ok, response=pcall(noctalia.json.decode,raw or "")
          if not ok or type(response)~="table" or response.version~=1 or response.id~=id or type(response.ok)~="boolean" then
            settle(id,nil,errorValue("invalid_response","Invalid Dwork IPC response")); return
          end
          noctalia.removeFile(current.path)
          if response.ok then settle(id,response.result,nil) else settle(id,nil,response.error or errorValue("operation_failed","Dwork request failed")) end
        end)
        if not accepted then job.reading=false end
      end
    end
  end
end
function client.busy() return outstanding > 0 end
return client

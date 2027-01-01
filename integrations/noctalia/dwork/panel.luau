--!nonstrict
-- Standalone Dwork workspace manager. UI consumes the same bridge contract as IPC;
-- no direct CLI flags or ownership decisions live in this panel.
local opened, generation, counter, sample = false, 0, 0, false
local rows, query, notice, errorText = {}, "", nil, nil
local loading, metricLoading, compatible = false, false, false
local operation, polling, starting, confirmation = nil, false, false, nil
local scan = nil
local render, refresh, poll, scanNow, addCandidate, startOperation
local function tr(key, params) return noctalia.tr(key, params) end
local actionNames = {start=tr("action.start"), up=tr("action.start"), switch=tr("action.switch"), stop=tr("action.stop"), down=tr("action.stop"), lock=tr("action.lock"), unlock=tr("action.unlock")}

local function api(method, params, callback)
  local dir = noctalia.pluginDir()
  if not dir or not noctalia.commandExists("python3") then callback(nil, tr("panel.missing_python")); return end
  counter = counter + 1
  local rawId = string.format("%.0f%06d", noctalia.nowMs(), counter)
  local id = string.rep("0", math.max(0, 32-#rawId)) .. rawId
  local request = noctalia.json.encode({version=1,id=id,method=method,params=params})
  local epoch = generation
  local accepted = noctalia.runAsync({"python3","-B",dir.."/bridge.py","local",request}, function(res)
    if not opened or epoch ~= generation then return end
    local ok, response = pcall(noctalia.json.decode, res and res.stdout or "")
    if not res or res.exitCode ~= 0 or not ok or type(response) ~= "table" or response.version ~= 1 or response.id ~= id or type(response.ok) ~= "boolean" then
      callback(nil, tr("panel.unavailable")); return
    end
    if not response.ok then callback(nil, type(response.error)=="table" and response.error.message or tr("panel.failed")); return end
    callback(response.result, nil)
  end, 45000)
  if not accepted then callback(nil, tr("panel.queue_failed")) end
end

local function pill(text, active)
  return ui.row({fill=active and "primary/0.18" or "surface_container_highest", radius=6,paddingH=8,paddingV=4}, {
    ui.label({text=text,fontSize=10,color=active and "primary" or "on_surface_variant"})
  })
end

local sampleIcons = {["InShopa"]="inshopa.png", ["Ekipma"]="ekipma.png", ["Social Puppy"]="social-puppy.png", ["Tactic"]="tactic.png"}
local function workspaceIcon(w)
  if sample and sampleIcons[w.name] then
    return ui.image({path=noctalia.pluginDir().."/assets/sample/"..sampleIcons[w.name],width=28,height=28,fit="contain",radius=4})
  end
  local icon = type(w.display)=="table" and w.display.icon or nil
  local root = type(w.path)=="string" and w.path:gsub("/+$","") or ""
  if type(icon)=="string" and root~="" and icon:sub(1,#root+1)==root.."/" and not icon:find("/../",1,true) and noctalia.fileExists(icon) then
    return ui.image({path=icon,width=28,height=28,fit="contain",radius=4})
  end
  return ui.glyph({name="folder-code",size=25,color="on_surface_variant"})
end

local function counts(w)
  local c=type(w.containers)=="table" and w.containers or {}
  local h=type(w.host_services)=="table" and w.host_services or {}
  local t=type(w.tasks)=="table" and w.tasks or {}
  local active=0
  for _,service in ipairs(h) do if service.state=="active" or service.state=="reloading" then active=active+1 end end
  return c.running or 0,c.total or 0,active,#h,t.running or 0
end

local function same(a,b)
  local ar,at=counts(a); local br,bt=counts(b)
  return a.name==b.name and a.path==b.path and a.status==b.status and ar==br and at==bt
end

refresh=function()
  if sample or loading then render(); return end
  loading=true; compatible=false; errorText=nil; render()
  api("workspaces.list",{},function(doc,err)
    loading=false
    if err or type(doc)~="table" or type(doc.workspaces)~="table" then errorText=err or tr("panel.invalid_inventory"); render(); return end
    rows=doc.workspaces; compatible=true; noctalia.state.set("inventory_cache",rows); render()
    local needed=false
    for _,w in ipairs(rows) do local n=counts(w); if n>0 then needed=true; break end end
    if not needed or metricLoading then return end
    metricLoading=true
    api("workspaces.list",{metrics=true},function(metrics,_)
      metricLoading=false
      if type(metrics)=="table" and type(metrics.workspaces)=="table" then
        for _,w in ipairs(rows) do
          for _,m in ipairs(metrics.workspaces) do if same(w,m) then w.container_metrics=m.container_metrics; break end end
        end
      end
      noctalia.state.set("inventory_cache",rows)
      render()
    end)
  end)
end

poll=function(wait)
  if not opened or sample or polling then return end
  polling=true
  api("operation.status",{wait=wait==true},function(state,err)
    polling=false
    if err then errorText=err; render(); return end
    if type(state)~="table" or type(state.running)~="boolean" or (state.running and type(state.id)~="string") then errorText=tr("panel.invalid_operation"); render(); return end
    local wasRunning=operation and operation.running
    errorText=nil
    if state.running or (operation and operation.id==state.id) then operation=state
    elseif wasRunning and not state.id then
      -- A vanished or unreadable session must not leave the old busy view stuck.
      operation={id=operation.id,action=operation.action,name=operation.name,running=false,
        exit_code=1,error=state.error or tr("panel.invalid_operation"),output=operation.output}
    elseif state.error then errorText=state.error end
    render()
    if state.running then poll(true) elseif wasRunning then refresh() end
  end)
end

startOperation=function(action,name)
  if not compatible or loading or starting or polling or (operation and operation.running) then return end
  starting=true; confirmation=nil; notice=nil; errorText=nil; render()
  api("operation.start",{action=action,workspace=name,confirmed=true},function(state,err)
    starting=false
    if err then errorText=err; render(); return end
    operation=state; render()
    if state.running then poll(false) else refresh() end
  end)
end

local function answer(approve)
  local state=operation; local prompt=state and state.prompt
  if not state or not state.running or type(prompt)~="table" or prompt.responding then return end
  prompt.responding=true; render()
  api("operation.answer",{operation_id=state.id,prompt_id=prompt.id,approve=approve},function(_,err)
    if err then errorText=err; prompt.responding=false end
    render(); poll(false)
  end)
end

scanNow=function()
  if not scan or scan.loading or scan.adding then return end
  local roots={}
  if scan.root~="" then table.insert(roots,scan.root) else
    local configured=noctalia.getConfig("scan_dirs")
    if type(configured)=="table" then for _,root in ipairs(configured) do if type(root)=="string" and root~="" and #roots<8 then table.insert(roots,root) end end end
  end
  if #roots==0 then roots={"~/projects"} end
  local selected=scan; selected.loading=true; selected.rows={}; errorText=nil; render()
  api("workspaces.scan",{roots=roots},function(doc,err)
    if scan~=selected then return end
    scan.loading=false
    if err then errorText=err else scan.rows=doc.candidates or {}; if type(doc.errors)=="table" and #doc.errors>0 then errorText=tr("panel.partial_scan") end end
    render()
  end)
end

addCandidate=function(path)
  if not scan or scan.loading or scan.adding or starting or (operation and operation.running) then return end
  local selected=scan; scan.adding=path; errorText=nil; render()
  api("workspaces.add",{path=path,confirmed=true},function(_,err)
    if scan~=selected then return end
    scan.adding=nil
    if err then errorText=err; render(); return end
    for i,c in ipairs(scan.rows) do if c.path==path then table.remove(scan.rows,i); break end end
    notice=tr("panel.added")
    if #scan.rows==0 then scan=nil; query="" end
    refresh(); render()
  end)
end

function onSearch(value) query=value or ""; render() end
function onScanRoot(value) if scan and not scan.loading and not scan.adding then scan.root=value or ""; render() end end

local function card(w,index)
  local cr,ct,hr,ht,taskRunning=counts(w)
  local active=cr+hr+taskRunning>0
  local partial=(cr>0 and cr<ct) or (hr>0 and hr<ht) or (active and ((ct>0 and cr==0) or (ht>0 and hr==0)))
  local status=active and (partial and noctalia.tr("status.partial") or noctalia.tr("status.running")) or noctalia.tr("status."..w.status)
  if not active and w.status=="containers" and ct==0 and ht==0 then status=noctalia.tr("status.no_containers") end
  if status=="status."..w.status then status=w.status:gsub("_"," ") end
  local badges={pill(status,active)}
  if ct>0 then table.insert(badges,pill(tr("panel.containers",{running=cr,total=ct}),false)) end
  if ht>0 then table.insert(badges,pill(tr("panel.host",{running=hr,total=ht}),false)) end
  if taskRunning>0 then table.insert(badges,pill(tr("panel.tasks",{count=taskRunning}),false)) end
  local protected=0
  for _,member in ipairs(w.members or {}) do if member.protected then protected=protected+1 end end
  if w.temporary_locked then table.insert(badges,pill(noctalia.tr("status.locked"),true))
  elseif protected>0 then table.insert(badges,pill(noctalia.tr("status.protected"),true)) end
  local m=w.container_metrics
  if type(m)=="table" and type(m.sampled_containers)=="number" and m.sampled_containers>0 and type(m.cpu_percent)=="number" and type(m.memory_bytes)=="number" then
    table.insert(badges,pill(string.format("CPU %.1f%% · RAM %.1f MiB",m.cpu_percent,m.memory_bytes/1048576),false))
  end
  local enabled=not sample and compatible and not loading and not starting and not polling and not(operation and operation.running)
  local start=enabled and w.directory_available and w.status~="different_target" and w.status~="docker_unavailable"
  local controls={}
  for _,a in ipairs({{"start","player-play",start},{"switch","arrows-exchange",start},{"stop","player-stop",enabled},{w.temporary_locked and "unlock" or "lock",w.temporary_locked and "lock-open" or "lock",enabled}}) do
    local action=a[1]
    table.insert(controls,ui.button({glyph=a[2],tooltip=actionNames[action],variant=action=="start" and not active and "primary" or "outline",controlSize="sm",enabled=a[3],onClick=function()
      if action=="start" or action=="switch" then startOperation(action,w.name)
      else confirmation={action=action,name=w.name}; render() end
    end}))
  end
  return ui.column({key="workspace-"..index,fill="surface_container",radius=12,padding=8,gap=4,align="stretch"},{
    ui.row({align="center",gap=9},{ui.box({width=8,height=8,radius=4,fill=active and "primary" or "on_surface_variant"}),workspaceIcon(w),
      ui.column({gap=2,flexGrow=1},{ui.label({text=w.name,fontSize=13,fontWeight="bold",color="on_surface"}),ui.label({text=w.path,fontSize=11,color="on_surface_variant",maxLines=1,tooltip=w.path})}),
      ui.row({gap=4,align="center"},badges)}),
    ui.row({gap=4,align="center"},controls)
  })
end

local function operationView()
  local state=operation or {running=true,action="up",name="",output=""}
  local result=state.running and tr("panel.working") or state.exit_code==0 and tr("panel.finished") or "Exit "..tostring(state.exit_code or "?")
  local items={ui.row({gap=8,align="center",justify="space_between"},{ui.label({text=(actionNames[state.action] or state.action or "Operation").." — "..(state.name or ""),fontSize=16,fontWeight="bold",flexGrow=1,color="on_surface"}),pill(result,state.running or state.exit_code==0)})}
  local failure=not state.running and state.exit_code~=0 and (state.error or (state.output or ""):match("dwork: ([^\n]+)%s*$"))
  if failure then table.insert(items,ui.label({text=failure,color="error",fontSize=12,maxLines=4})) end
  table.insert(items,ui.scroll({key="operation-log",flexGrow=1,align="stretch"},{ui.column({fill="surface_container",padding=12,radius=8,align="stretch"},{ui.label({text=state.output~="" and (state.output or "") or tr("panel.planning"),fontFamily="monospace",fontSize=11,color="on_surface"})})}))
  if state.running and type(state.prompt)=="table" then
    table.insert(items,ui.column({fill="surface_container_high",radius=10,padding=10,gap=8,align="stretch"},{ui.label({text=state.prompt.prompt,fontWeight="bold",color="on_surface",maxLines=5}),ui.row({gap=8,justify="end"},{ui.button({text=tr("panel.cancel"),variant="ghost",enabled=not state.prompt.responding,onClick=function() answer(false) end}),ui.button({text=tr("panel.confirm"),variant="primary",enabled=not state.prompt.responding,onClick=function() answer(true) end})})}))
  elseif state.running then table.insert(items,ui.label({text=tr("panel.waiting"),fontSize=11,color="on_surface_variant"}))
  else table.insert(items,ui.row({justify="end"},{ui.button({text=tr("panel.back"),variant="primary",onClick=function() operation=nil; errorText=nil; render(); refresh() end})})) end
  return ui.column({gap=10,align="stretch",flexGrow=1},items)
end

local function scanView()
  local items={ui.row({gap=6,align="center"},{ui.input({key="scan-root",value=scan.root,placeholder=tr("panel.scan_root"),flexGrow=1,enabled=not scan.loading and not scan.adding,onChange="onScanRoot"}),ui.button({text=tr("panel.scan"),glyph="refresh",variant="primary",enabled=not scan.loading and not scan.adding,onClick=scanNow}),ui.button({text=tr("panel.cancel"),variant="ghost",enabled=not scan.adding,onClick=function() scan=nil; errorText=nil; render() end})}),ui.label({text=tr("panel.scan_hint"),fontSize=11,color="on_surface_variant"})}
  local cards={}
  for i,c in ipairs(scan.rows) do if type(c.path)=="string" then table.insert(cards,ui.row({key="candidate-"..i,fill="surface_container",radius=10,padding=10,gap=8,align="center"},{ui.column({flexGrow=1,gap=2},{ui.label({text=c.path:match("[^/]+$") or c.path,fontWeight="bold"}),ui.label({text=c.path,maxLines=1,fontSize=11,color="on_surface_variant"})}),pill(c.kind=="configured" and "dwork.yml" or "Compose",false),ui.button({text=scan.adding==c.path and tr("panel.adding") or tr("panel.add"),variant="outline",enabled=not scan.loading and not scan.adding,onClick=function() addCandidate(c.path) end})})) end end
  if scan.loading then table.insert(items,ui.label({text=tr("panel.scanning"),color="on_surface_variant"})) elseif #cards==0 then table.insert(items,ui.label({text=tr("panel.no_candidates"),color="on_surface_variant"})) else table.insert(items,ui.scroll({flexGrow=1,gap=6,align="stretch"},cards)) end
  return ui.column({gap=8,flexGrow=1,align="stretch"},items)
end

render=function()
  local busy=starting or (operation and operation.running)
  local items={ui.row({gap=8,align="center"},{ui.image({path=noctalia.pluginDir().."/assets/logo.svg",width=23,height=23,fit="contain",colorize=true}),ui.label({text=tr("panel.title"),fontSize=16,fontWeight="bold",color="on_surface",flexGrow=1}),ui.button({glyph="refresh",variant="outline",tooltip=tr("panel.refresh"),enabled=not sample and not loading,onClick=function() if busy then poll(false) else refresh() end end}),ui.button({glyph="settings",variant="ghost",tooltip=tr("panel.settings"),onClick=function() noctalia.openSettings() end}),ui.button({glyph="close",variant="ghost",tooltip=tr("panel.close"),onClick=function() panel.close() end})})}
  if sample then table.insert(items,ui.label({text="Preview · sample data (actions disabled)",fontSize=11,color="on_surface_variant"})) end
  if notice then table.insert(items,ui.label({text=notice,fontSize=11,color="primary",maxLines=2})) end
  if errorText then table.insert(items,ui.label({text=errorText,fontSize=12,color="error",maxLines=3})) end
  if starting or operation then table.insert(items,operationView())
  elseif confirmation then table.insert(items,ui.column({gap=10,fill="surface_container",padding=12,radius=9,align="stretch"},{ui.label({text=(actionNames[confirmation.action] or confirmation.action).." "..confirmation.name.."?",fontWeight="bold"}),ui.label({text=tr("panel.confirm_hint"),color="on_surface_variant",maxLines=3}),ui.row({gap=8,justify="end"},{ui.button({text=tr("panel.cancel"),variant="ghost",onClick=function() confirmation=nil;render() end}),ui.button({text=tr("panel.confirm"),variant="primary",onClick=function() local c=confirmation; if c then startOperation(c.action,c.name) end end})})}))
  elseif scan then table.insert(items,scanView())
  else
    table.insert(items,ui.row({gap=8,align="center"},{ui.input({key="workspace-search",placeholder=tr("panel.search"),value=query,glyph="search",flexGrow=1,onChange="onSearch"}),ui.label({text=tostring(#rows),fontSize=11,color="on_surface_variant"}),ui.button({text=tr("panel.scan"),glyph="folder-code",variant="outline",enabled=not sample and compatible and not loading,onClick=function() scan={root="",rows={},loading=false};scanNow() end})}))
    if loading then table.insert(items,ui.label({text=tr("panel.loading"),fontSize=11,color="on_surface_variant"})) end
    local cards={}; local q=query:lower()
    for i,w in ipairs(rows) do if q=="" or w.name:lower():find(q,1,true) or w.path:lower():find(q,1,true) then table.insert(cards,card(w,i)) end end
    if #cards>0 then table.insert(items,ui.scroll({key="workspace-list",flexGrow=1,gap=6,align="stretch"},cards)) elseif not loading then table.insert(items,ui.label({text=tr("panel.no_match"),color="on_surface_variant"})) end
  end
  panel.render(ui.column({key="dwork-panel",flexGrow=1,gap=10,align="stretch"},items))
end

local function sampleRows()
  local function workspace(name, running, total, hostRunning, hostTotal, locked)
    local host={}
    for i=1,hostTotal do table.insert(host,{name="service-"..i,state=i<=hostRunning and "active" or "inactive"}) end
    return {name=name,path="~/Projects/"..name,status=total>0 and "containers" or "host_only",directory_available=true,
      temporary_locked=locked,containers=total>0 and {running=running,total=total} or nil,host_services=host,tasks={running=0,unresolved=0},members={},
      container_metrics=running>0 and {cpu_percent=8.4,memory_bytes=356515840,sampled_containers=running} or nil}
  end
  return {workspace("InShopa",2,2,2,2,false),workspace("Ekipma",1,3,0,1,false),workspace("Social Puppy",0,0,1,1,false),workspace("Tactic",0,2,0,0,true)}
end
function onOpen(context)
  opened=true; generation=generation+1; polling=false; starting=false; loading=false; metricLoading=false; confirmation=nil; scan=nil; errorText=nil; notice=nil
  sample=tostring(context or "")=="sample"
  if operation and not operation.running then operation=nil end
  if sample then
    -- Documentation preview only: bundled branding, synthetic data, no CLI or workspace mutation.
    operation=nil; compatible=false; rows=sampleRows(); query=""; render(); return
  end
  local cached=noctalia.state.get("inventory_cache")
  rows=type(cached)=="table" and cached or {}; query=""; refresh(); poll(false); render()
end
function onClose() opened=false; generation=generation+1 end
function update() if opened and operation and operation.running then poll(true) end end
noctalia.state.watch("ipc_change", function(change)
  if not opened or sample or type(change)~="table" then return end
  if change.method=="workspaces.add" then refresh() else poll(false) end
end)
noctalia.setUpdateInterval(1000)
render()

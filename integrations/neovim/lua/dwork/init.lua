-- Dwork owns lifecycle policy. This adapter only observes and hands off to its
-- interactive CLI; never cache consent or reinterpret an exit code as approval.
local M = {}
local config = { executable = "dwork", timeout_ms = 15000 }
local operation = false
local actions = {
  { label = "Open folder in new tab", id = "open" },
  { label = "Start workspace", id = "up" },
  { label = "Switch workspace", id = "switch" },
  { label = "Stop workspace", id = "down" },
}
local function notify(message, level)
  vim.notify(message, level or vim.log.levels.INFO, { title = "Dwork" })
end
local function printable(value)
  return tostring(value):gsub("[%z\1-\31\127]", "?")
end
local function executable()
  local resolved
  if config.executable ~= "dwork" then
    if vim.fn.executable(config.executable) == 1 then resolved = config.executable end
  else
    local dirs = vim.split(vim.env.PATH or "", ":", { plain = true })
    table.insert(dirs, vim.fn.expand("~/.local/bin"))
    for _, dir in ipairs(dirs) do
      if dir:sub(1, 1) == "/" and vim.fn.executable(dir .. "/dwork") == 1 then
        resolved = dir .. "/dwork"; break
      end
    end
  end
  if not resolved then
    error("Dwork executable not found; install Dwork or set executable in require('dwork').setup()")
  end
  return resolved
end
local function environment()
  local env = vim.fn.environ()
  -- Even an empty DWORK_FRONTEND_DIR changes CLI confirmation behavior. Remove it!
  env.DWORK_FRONTEND_DIR = nil
  return env
end
local function system_environment()
  local env = environment()
  if vim.fn.has("nvim-0.11") == 1 then return env end
  -- Neovim 0.10 vim.system(clear_env=true) forwards env directly to uv.spawn,
  -- which expects an array of KEY=VALUE strings. 0.11 converts a dictionary.
  local list = {}
  for key, value in pairs(env) do
    table.insert(list, key .. "=" .. value)
  end
  return list
end
local function count(value)
  return type(value) == "number" and value >= 0 and value % 1 == 0
end
function M.decode_inventory(stdout)
  local ok, data = pcall(vim.json.decode, stdout)
  if not ok or type(data) ~= "table" or data.schema_version ~= 1
      or data.scope ~= "registered" or type(data.workspaces) ~= "table"
      or not vim.islist(data.workspaces) then
    error("Unsupported Dwork inventory; Dwork CLI 0.7.0+ is required")
  end
  local seen = {}
  for _, item in ipairs(data.workspaces) do
    if type(item) ~= "table" or type(item.name) ~= "string"
        or not item.name:match("^[A-Za-z0-9][A-Za-z0-9_.-]*$")
        or type(item.path) ~= "string" or item.path:sub(1, 1) ~= "/"
        or item.path:find("%z") or item.path:find("[\r\n]")
        or type(item.directory_available) ~= "boolean" or seen[item.name] then
      error("Invalid Dwork workspace inventory")
    end
    seen[item.name] = true
  end
  return data.workspaces
end
function M.format_workspace(item)
  local status = type(item.status) == "string" and printable(item.status) or "unknown"
  local details = { status }
  local containers = item.containers
  if type(containers) == "table" and count(containers.running) and count(containers.total) then
    table.insert(details, tostring(containers.running) .. "/" .. tostring(containers.total) .. " containers")
  else
    table.insert(details, "containers unknown")
  end
  local tasks = item.tasks
  if type(tasks) == "table" and count(tasks.running) and count(tasks.unresolved) then
    table.insert(details, tostring(tasks.running) .. " tasks; " .. tostring(tasks.unresolved) .. " unresolved")
  end
  if type(item.host_services) == "table" and vim.islist(item.host_services) then
    local active, unknown = 0, 0
    local known = { inactive=true, failed=true, missing=true, activating=true, deactivating=true }
    for _, service in ipairs(item.host_services) do
      local state = type(service) == "table" and service.state or nil
      if state == "active" or state == "reloading" then active = active + 1
      elseif type(state) ~= "string" or not known[state] then unknown = unknown + 1 end
    end
    table.insert(details, ("%d%s/%d host services"):format(active, unknown > 0 and "+" or "", #item.host_services))
  end
  if item.protected == true or item.temporary_locked == true then
    table.insert(details, "protected")
  end
  return ("%s [%s]  %s"):format(item.name, table.concat(details, " · "), printable(item.path))
end
local function inventory(callback)
  local ok, err = pcall(function()
    local exe = executable()
    vim.system({ exe, "list", "--json" }, {
      text = true, clear_env = true, env = system_environment(), timeout = config.timeout_ms,
    }, vim.schedule_wrap(function(result)
      if result.code ~= 0 then
        notify("Inventory failed (exit " .. tostring(result.code) .. "): " .. printable(result.stderr or ""), vim.log.levels.ERROR)
        return
      end
      local success, rows = pcall(M.decode_inventory, result.stdout or "")
      if not success then notify(rows, vim.log.levels.ERROR); return end
      callback(rows, exe)
    end))
  end)
  if not ok then notify(err, vim.log.levels.ERROR) end
end
function M.lifecycle_argv(exe, action, name)
  assert(action == "up" or action == "switch" or action == "down", "Unsupported lifecycle action")
  assert(type(name) == "string" and name:match("^[A-Za-z0-9][A-Za-z0-9_.-]*$"), "Invalid workspace name")
  local argv = { exe, action, name }
  if action ~= "down" then table.insert(argv, "--confirm-plan") end
  return argv
end
local function open_folder(item)
  if not item.directory_available or vim.fn.isdirectory(item.path) ~= 1 then
    notify("Workspace directory unavailable", vim.log.levels.ERROR); return
  end
  vim.cmd("tabnew")
  vim.cmd("tcd " .. vim.fn.fnameescape(item.path))
  notify("Tab-local working directory: " .. printable(item.path))
end
local function launch_terminal(exe, action, item)
  if operation then notify("A Dwork operation terminal is already running", vim.log.levels.WARN); return end
  local ok, err = pcall(function()
    vim.cmd("botright new")
    local buf = vim.api.nvim_get_current_buf()
    operation = true
    -- Real PTY: CLI prints its freshly generated plan and asks the human.
    -- termopen is available in Neovim 0.10; jobstart(term=true) replaces it in 0.11.
    local opts = {
      clear_env = true, env = environment(),
      on_exit = function(_, code)
        vim.schedule(function()
          operation = false
          notify("Dwork CLI exited (" .. tostring(code) .. "); review terminal output (exit 0 can include cancellation).")
        end)
      end,
    }
    local argv = M.lifecycle_argv(exe, action, item.name)
    local job
    if vim.fn.has("nvim-0.11") == 1 then
      opts.term = true
      job = vim.fn.jobstart(argv, opts)
    else
      job = vim.fn.termopen(argv, opts)
    end
    if job <= 0 then
      operation = false
      vim.api.nvim_buf_delete(buf, { force = true })
      error("Failed to start the Dwork terminal")
    end
    vim.cmd("startinsert")
  end)
  if not ok then operation = false; notify(err, vim.log.levels.ERROR) end
end
local function operate(item, action)
  -- Reject stale name/path pairs before displaying a new CLI activation plan.
  inventory(function(rows, exe)
    for _, current in ipairs(rows) do
      if current.name == item.name and current.path == item.path then
        if action == "open" then open_folder(current)
        else launch_terminal(exe, action, current) end
        return
      end
    end
    notify("Workspace registration changed; select it again", vim.log.levels.WARN)
  end)
end
function M.pick(action)
  if action and action ~= "open" and action ~= "up" and action ~= "switch" and action ~= "down" then
    error("Unsupported Dwork action")
  end
  inventory(function(rows)
    if #rows == 0 then notify("No registered workspaces. Use dwork register first."); return end
    vim.ui.select(rows, { prompt = "Dwork workspaces", format_item = M.format_workspace }, function(item)
      if not item then return end
      if action then operate(item, action); return end
      vim.ui.select(actions, { prompt = item.name .. ": select an action",
        format_item = function(entry) return entry.label end }, function(entry)
        if entry then operate(item, entry.id) end
      end)
    end)
  end)
end
function M.setup(opts)
  opts = opts or {}
  if opts.executable ~= nil then
    assert(type(opts.executable) == "string" and opts.executable:sub(1, 1) == "/",
      "Dwork executable override must be an absolute path")
    config.executable = opts.executable
  end
  if opts.timeout_ms ~= nil then
    assert(count(opts.timeout_ms) and opts.timeout_ms > 0, "Invalid inventory timeout")
    config.timeout_ms = opts.timeout_ms
  end
end
return M

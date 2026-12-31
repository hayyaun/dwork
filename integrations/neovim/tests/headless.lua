local root = vim.fn.fnamemodify(debug.getinfo(1, "S").source:sub(2), ":p:h:h")
vim.opt.runtimepath:prepend(root)
vim.cmd("runtime plugin/dwork.lua")
local plugin = require("dwork")
assert(vim.fn.exists(":Dwork") == 2)
assert(vim.fn.exists(":DworkStart") == 2)
assert(vim.fn.exists(":DworkStop") == 2)
assert(vim.fn.exists(":DworkSwitch") == 2)
assert(vim.fn.exists(":DworkOpen") == 2)
assert(not pcall(plugin.decode_inventory, '{"schema_version":2,"scope":"registered","workspaces":[]}'))
assert(not pcall(plugin.decode_inventory, '{"schema_version":1,"scope":"registered","workspaces":[{"name":"--help","path":"/tmp/x","directory_available":true}]}'))
assert(#plugin.decode_inventory('{"schema_version":1,"scope":"registered","workspaces":[]}') == 0)
local unknown = plugin.format_workspace({ name="Unknown", path="/tmp", status="new_status", containers=vim.NIL,
  host_services={{state="unavailable"}} })
assert(unknown:find("containers unknown", 1, true) and unknown:find("0+/1 host services", 1, true))
assert(vim.deep_equal(plugin.lifecycle_argv("/some path/dwork", "switch", "Atlas"),
  {"/some path/dwork","switch","Atlas","--confirm-plan"}))
assert(vim.deep_equal(plugin.lifecycle_argv("dwork", "down", "Atlas"), {"dwork","down","Atlas"}))
assert(not pcall(plugin.lifecycle_argv, "dwork", "up", "--help"))
assert(not pcall(plugin.setup, {executable="./dwork"}))
local exe = assert(vim.env.DWORK_TEST_EXECUTABLE)
local path = assert(vim.env.DWORK_TEST_PROJECT)
plugin.setup({ executable=exe })
local selection = "cancel"
vim.ui.select = function(rows, opts, cb)
  assert(#rows == 1 and rows[1].name == "Atlas")
  assert(opts.format_item(rows[1]):find("host_only", 1, true))
  if selection == "cancel" then cb(nil) else cb(rows[1]) end
  selection = "done"
end
local notices = {}
vim.notify = function(message)
  table.insert(notices, tostring(message))
end
local function await(predicate, name)
  assert(vim.wait(12000, predicate, 20), "Timed out waiting for " .. name .. ": " .. vim.inspect(notices))
end
vim.cmd("DworkStart")
await(function() return selection == "done" end, "cancelled picker")
assert(vim.bo.buftype ~= "terminal")
selection = "open"
vim.cmd("DworkOpen")
await(function() return vim.fn.getcwd() == path end, "tab-local open")
assert(vim.fn.getcwd(-1, -1) ~= path, "Open should leave global cwd unchanged")
selection = "start"
vim.cmd("DworkStart")
await(function() return vim.bo.buftype == "terminal" and vim.b.terminal_job_id ~= nil end, "terminal")
local function terminal_text()
  return table.concat(vim.api.nvim_buf_get_lines(0, 0, -1, false), "\n")
end
await(function() return terminal_text():find("Apply the listed workspace plan", 1, true) ~= nil end, "real plan")
assert(terminal_text():find("Atlas", 1, true))
assert(not terminal_text():find("waiting for frontend confirmation", 1, true))
vim.api.nvim_chan_send(vim.b.terminal_job_id, "n\n")
await(function() return terminal_text():find("Cancelled; nothing changed.", 1, true) ~= nil end, "decline")
print("PASS: commands, schema, unknown status, cancelled picker, tab-local folder, real forced CLI confirmation and decline")
vim.cmd("qa!")

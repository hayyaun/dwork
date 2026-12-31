if vim.g.loaded_dwork_workspaces then return end
if vim.fn.has("nvim-0.10") ~= 1 then
  vim.notify("Dwork Workspaces requires Neovim 0.10+", vim.log.levels.WARN)
  return
end
vim.g.loaded_dwork_workspaces = true
for command, action in pairs({
  Dwork = "menu", DworkOpen = "open", DworkStart = "up",
  DworkSwitch = "switch", DworkStop = "down",
}) do
  vim.api.nvim_create_user_command(command, function()
    require("dwork").pick(action ~= "menu" and action or nil)
  end, { desc = "Dwork registered workspaces: " .. action })
end

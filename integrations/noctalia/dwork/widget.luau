--!nonstrict
barWidget.render(ui.image({path=noctalia.pluginDir().."/assets/logo.svg",width=17,height=17,fit="contain",colorize=true}))
barWidget.setTooltip("Dwork — Workspaces")
function onClick() noctalia.togglePanel("hayyaun/dwork:manager") end

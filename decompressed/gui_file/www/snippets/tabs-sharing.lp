--pretranslated: do not change this file
gettext.textdomain("webui-core")

local session = ngx.ctx.session
if session:hasAccess("/modals/contentsharing-modal.lp") and session:hasAccess("/modals/printersharing-modal.lp") then
  local printer = require("datamodel").get("uci.printersharing.config.enabled")
  if printer and printer[1] and printer[1].value ~= nil then
    local items = {
      {"contentsharing-modal.lp", T"Content Sharing"},
      {"printersharing-modal.lp", T"Printer Sharing"},
    }
    require("sharedModalTabHelper").createModalTab(items)
  end
end

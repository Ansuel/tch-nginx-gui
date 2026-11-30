--pretranslated: do not change this file

gettext.textdomain('webui-core')

local mesh = require("easymesh_helper")
local proxy = require("datamodel")
local ui = require("web.ui_helper")
local json = require("dkjson")
local fields = {
  {"controller", T"Controller AL MAC"},
  {"bridge", T"LAN bridge"},
  {"uplink", T"Ethernet uplink"},
  {"ap_iface", T"Wi-Fi access point interface"},
  {"radio_iface", T"Radio interface (optional)"},
  {"channel", T"Channel"},
  {"operating_class", T"Operating class"},
  {"tx_power", T"Transmit power (dBm)"},
}

local success, message
if ngx.req.get_method() == "POST" then
  local args = ngx.req.get_post_args()
  if args.action == "SAVE" and args.setup_mode == "booster" then
    local data = {enabled = args.enabled, apply = args.apply}
    for _, field in ipairs(fields) do data[field[1]] = args[field[1]] end
    if string.untaint then
      for key, value in pairs(data) do
        if type(value) == "string" or (string.istainted and string.istainted(value)) then
          data[key] = string.untaint(value)
        end
      end
    end
    success, message = proxy.set("rpc.system.easymesh.boosterConfigure", json.encode(data))
    if success then success, message = proxy.apply() end
    if success then message = T"EasyMesh settings saved." end
  end
end

local current = mesh.booster_status()
ngx.print(ui.createHeader(T"EasyMesh", false, true))
ngx.print('<div class="modal-body"><form class="form-horizontal" method="post" action="/modals/easy-mesh-configuration.lp">')
ngx.print('<input type="hidden" name="setup_mode" value="booster">')
if message then
  local safe_message = tostring(message):gsub("&", "&amp;"):gsub("<", "&lt;"):gsub(">", "&gt;")
  ngx.print(ui.createAlertBlock(safe_message,
    {alert={class=success and "alert alert-success" or "alert alert-error"}}))
end
ngx.print(ui.createLabel(T"Agent service", current.running and T"Running" or T"Stopped"))
ngx.print(ui.createAlertBlock(T"Use a wired LAN bridge. Applying profiles replaces the selected access point's SSID and password with the controller's settings.",
  {alert={class="alert alert-info"}}))
ngx.print(ui.createInputSelect(T"Role", "enabled", {{"0", T"Disabled"}, {"1", T"Ethernet booster"}}, current.enabled or "0"))
ngx.print(ui.createInputSelect(T"Wi-Fi profiles", "apply",
  {{"0", T"Observe only"}, {"1", T"Apply controller profiles"}}, current.apply or "0"))
for _, field in ipairs(fields) do
  ngx.print(ui.createInputText(field[2], field[1], current[field[1]] or ""))
end
ngx.print('</form></div>')
ngx.print(ui.createFooter())

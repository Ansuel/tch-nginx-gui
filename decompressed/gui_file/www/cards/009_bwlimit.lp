--pretranslated: do not change this file
gettext.textdomain('webui-core')

local format = string.format
local ui_helper = require("web.ui_helper")
local content_helper = require("web.content_helper")

local MODAL = "/modals/bwlimit-modal.lp"
local MAX_ROWS = 3

local function plain(value)
  if value and string.untaint then value = string.untaint(value) end
  return tostring(value or "")
end

local function escape(value)
  return (plain(value):gsub("[&<>\"']", {
    ["&"] = "&amp;", ["<"] = "&lt;", [">"] = "&gt;", ['"'] = "&quot;", ["'"] = "&#39;",
  }))
end

-- Same threshold as the modal and the engine: lower values mean "no limit"
local function limit(value)
  local number = tonumber(plain(value))
  if number and number >= 0.008 then return format("%g", number) end
end

local function readStatus()
  local status = {}
  local file = io.open("/tmp/bwlimit.status", "r")
  if file then
    for line in file:lines() do
      local key, value = line:match("^(%w+)=(.*)$")
      if key then status[key] = value end
    end
    file:close()
  end
  return status
end

-- Current device names by MAC, so that a rename shows up without saving the limits again
local function hostNames()
  local names = {}
  for _, host in ipairs(content_helper.getMatchedContent("rpc.hosts.host.") or {}) do
    local name = plain(host.FriendlyName)
    if name == "" then name = plain(host.HostName) end
    if name ~= "" then names[plain(host.MACAddress):lower()] = name end
  end
  return names
end

-- Device names and limits are only read for sessions that can open the modal
local modal_path, content, devices
local pending = false
if ngx.ctx.session:hasAccess(MODAL) then
  modal_path = MODAL
  content = { enabled = "uci.bwlimit.config.enabled" }
  content_helper.getExactContent(content)
  devices = {}
  local names
  for _, entry in ipairs(content_helper.getMatchedContent("uci.bwlimit.device.@.") or {}) do
    local down, up = limit(entry.down), limit(entry.up)
    if plain(entry.enabled) ~= "0" and plain(entry.mac) ~= "" and (down or up) then
      names = names or hostNames()
      local mac = plain(entry.mac)
      local name = names[mac:lower()] or plain(entry.name)
      devices[#devices + 1] = { name = name ~= "" and name or mac, down = down, up = up }
    end
  end
  table.sort(devices, function(a, b) return a.name:lower() < b.name:lower() end)
end

ngx.print('<div class="span3" id="bwlimit-card"><div class="smallcard">')
ngx.print(ui_helper.createCardHeader(T"Bandwidth Limiter", modal_path,
  modal_path and "enabled" or nil, content and content.enabled))
local status, light, text
if modal_path then
  status = readStatus()
  light, text = "2", T"Applying changes..."
  if plain(content.enabled) ~= "1" then
    light, text = "0", T"Limiter disabled"
  elseif status.state == "error" then
    light, text = "4", T"Limiter error"
  elseif #devices == 0 then
    text = T"No limits set"
  elseif status.state == "active" then
    light, text = "1", T"Limits active"
  else
    pending = true
  end
end

ngx.print('<div class="content card_bg" data-bg-text="&#xf3fd;" data-pending="', pending and "1" or "0",
  '"><div class="divtable">')

if modal_path then
  ngx.print(ui_helper.createSimpleLight(light, text))

  if plain(content.enabled) == "1" and status.state == "error" and status.message then
    ngx.print('<p class="subinfos">', escape(status.message), '</p>')
  end
  if #devices > 0 then
    ngx.print('<p class="subinfos">', format(N("<strong>%d</strong> " .. T"device with a limit",
      "<strong>%d</strong> " .. T"devices with a limit", #devices), #devices), '</p>')
    for index = 1, math.min(#devices, MAX_ROWS) do
      local device = devices[index]
      ngx.print('<p class="subinfos">', escape(device.name), ': <strong>&darr; ', device.down or "&ndash;",
        ' &uarr; ', device.up or "&ndash;", '</strong> Mbit/s</p>')
    end
    if #devices > MAX_ROWS then
      ngx.print('<p class="subinfos">', format(T"and %d more", #devices - MAX_ROWS), '</p>')
    end
  end
end

ngx.print('</div></div></div></div>')

if modal_path then
ngx.print([===[
<script>
$(function () {
    var element = document.getElementById("bwlimit-card");
    if (!element) return;
    var last = Date.now();
    function refresh() {
        // every 3 seconds while the limits are being applied, otherwise about every 9
        var pending = $(element).find(".content").attr("data-pending") === "1";
        if (!pending && Date.now() - last < 8500) return;
        last = Date.now();
        var send = window.modguiDashboardRead || $.ajax;
        return send({url: "/ajax/get_card.lua?modal=/modals/bwlimit-modal.lp",
            type: "GET", dataType: "html", timeout: 8000, cache: false
        }).done(function (html) {
            if (document.getElementById("bwlimit-card") !== element) return;
            // Keep the registered card element; discard scripts in the rendered response.
            var content = $("<div>").append($.parseHTML(html, document, false))
                .find("#bwlimit-card > .smallcard > .content");
            if (content.length === 1) $(element).find(".content").replaceWith(content);
        });
    }
    new modgui.createAjaxUpdateCard("bwlimit-card", null, "BwlimitCardInterval", 3000, refresh, true);
});
</script>
]===])
end

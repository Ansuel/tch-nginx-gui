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

-- Device names and limits are only read for sessions that can open the modal
local modal_path, content, devices
if ngx.ctx.session:hasAccess(MODAL) then
  modal_path = MODAL
  content = { enabled = "uci.bwlimit.config.enabled" }
  content_helper.getExactContent(content)
  devices = {}
  for _, entry in ipairs(content_helper.getMatchedContent("uci.bwlimit.device.@.") or {}) do
    local down, up = limit(entry.down), limit(entry.up)
    if plain(entry.enabled) ~= "0" and plain(entry.mac) ~= "" and (down or up) then
      local name = plain(entry.name)
      devices[#devices + 1] = { name = name ~= "" and name or plain(entry.mac), down = down, up = up }
    end
  end
  table.sort(devices, function(a, b) return a.name:lower() < b.name:lower() end)
end

ngx.print('<div class="span3" id="bwlimit-card"><div class="smallcard">')
ngx.print(ui_helper.createCardHeader(T"Bandwidth Limiter", modal_path,
  modal_path and "enabled" or nil, content and content.enabled))
ngx.print('<div class="content card_bg" data-bg-text="&#xf3fd;"><div class="divtable">')

if modal_path then
  local status = readStatus()
  local light, text = "2", T"Applying changes..."
  if plain(content.enabled) ~= "1" then
    light, text = "0", T"Limiter disabled"
  elseif status.state == "error" then
    light, text = "4", T"Limiter error"
  elseif #devices == 0 then
    text = T"No limits set"
  elseif status.state == "active" then
    light, text = "1", T"Limits active"
  end
  ngx.print(ui_helper.createSimpleLight(light, text))

  if plain(content.enabled) == "1" and status.state == "error" and status.message then
    ngx.print('<p class="subinfos">', escape(status.message), '</p>')
  end
  if #devices > 0 then
    ngx.print('<p class="subinfos">', format(N("<strong>%d</strong> device with a limit",
      "<strong>%d</strong> devices with a limit", #devices), #devices), '</p>')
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

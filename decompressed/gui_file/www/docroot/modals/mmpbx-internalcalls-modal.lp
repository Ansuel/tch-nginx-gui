--pretranslated: do not change this file

-- Enable localization
gettext.textdomain('webui-voice')

local proxy = require ("datamodel")
local ui_helper = require("web.ui_helper")
local message_helper = require("web.uimessage_helper")
local html_escape = require("web.web").html_escape

local profile_path = "uci.mmpbxinternalnet.profile."
local internal_network = "internal_net"
local dev_config = { "mmpbxbrcmfxsdev", "mmpbxbrcmdectdev", "mmpbxrvsipdev" }

-- Datamodel and post values are tainted userdata in ngx: they do not work as table
-- keys or in table.concat. Untaint them where they enter the page.
local function plain(value)
  if string.istainted(value) then
    return string.untaint(value)
  end
  return value
end

local function get_value(path)
  local result = proxy.get(path)
  return result and result[1] and plain(result[1].value) or ""
end

local function get_list(path)
  local values = {}
  for _, entry in ipairs(proxy.get(path) or {}) do
    if entry.param == "value" then
      values[#values + 1] = plain(entry.value)
    end
  end
  return values
end

-- Devices that can ring or place internal calls: name, friendly name.
local devices, device_known = {}, {}
for _, config in ipairs(dev_config) do
  for _, entry in ipairs(proxy.get("uci." .. config .. ".device.") or {}) do
    if entry.param == "user_friendly_name" then
      local name = plain(entry.path):match("([^%._@]+_dev_%d+)")
      if name and not device_known[name] then
        device_known[name] = true
        devices[#devices + 1] = { name, plain(entry.value) }
      end
    end
  end
end
table.sort(devices, function(a, b) return a[1] < b[1] end)

local function profile_names()
  local names = {}
  for _, entry in ipairs(proxy.getPN(profile_path, true) or {}) do
    local name = plain(entry.path):match("%.@?([^%.]+)%.$")
    if name and name:match("^internal_profile_%d+$") then
      names[#names + 1] = name
    end
  end
  table.sort(names, function(a, b) return tonumber(a:match("%d+$")) < tonumber(b:match("%d+$")) end)
  return names
end

local function number_valid(value)
  if type(value) ~= "string" and not string.istainted(value) then
    return false
  end
  return #value >= 1 and #value <= 32 and string.match(value, "^[%d%*#]+$") ~= nil
end

local function device_valid(value)
  return value == "" or device_known[value] == true
end

local function set_list(path, values)
  proxy.del(path)
  for index, value in ipairs(values) do
    proxy.add(path)
    proxy.set(path .. "@" .. index .. ".value", value)
  end
end

local function read_profile(name)
  local map = "uci.mmpbx.incoming_map.@incoming_map_" .. name .. "."
  return {
    name = name,
    number = get_value(profile_path .. "@" .. name .. ".number"),
    enabled = get_value(profile_path .. "@" .. name .. ".enabled") ~= "0",
    ring = get_list(map .. "device."),
    from = get_value("uci.mmpbx.internal_map.@internal_map_" .. name .. ".device"),
  }
end

local function list_equal(a, b)
  return table.concat(a, ",") == table.concat(b, ",")
end

-- Both configs are written in one save with a single apply: mmpbxinternalnet
-- first, then mmpbx.
local function save(posted)
  local names = profile_names()
  local kept, errors, used = {}, {}, {}
  local free_n = 0
  local taken = {}
  for _, name in ipairs(names) do
    taken[name] = true
  end
  while taken["internal_profile_" .. free_n] do
    free_n = free_n + 1
  end

  local function post(field)
    return plain(posted[field])
  end

  local function read_row(key, current)
    local row = { number = post("number_" .. key) or "", ring = {} }
    row.enabled = post("enabled_" .. key) == "1"
    row.from = post("from_" .. key) or ""
    for _, dev in ipairs(devices) do
      if post("ring_" .. key .. "_" .. dev[1]) == "1" then
        row.ring[#row.ring + 1] = dev[1]
      end
    end
    if not number_valid(row.number) then
      errors[#errors + 1] = T"Number must contain only digits, * and #, at most 32 characters."
    elseif used[row.number] then
      errors[#errors + 1] = T"Number must be unique: " .. html_escape(row.number)
    end
    used[row.number] = true
    if not device_valid(row.from) then
      errors[#errors + 1] = T"Invalid device."
    end
    return row
  end

  local rows, deleted = {}, {}
  for _, name in ipairs(names) do
    local key = name:match("%d+$")
    if post("delete_" .. key) == "1" then
      deleted[#deleted + 1] = name
    else
      rows[#rows + 1] = { name = name, row = read_row(key), current = read_profile(name) }
    end
  end
  local new_row
  if (post("new_number") or "") ~= "" then
    new_row = read_row("new")
    new_row.name = "internal_profile_" .. free_n
  end
  if #errors > 0 then
    return errors
  end

  local function remove(config, stype, section)
    proxy.del(string.format("uci.%s.%s.@%s.", config, stype, section))
  end
  for _, name in ipairs(deleted) do
    remove("mmpbxinternalnet", "profile", name)
    remove("mmpbx", "profile", name)
    remove("mmpbx", "internal_map", "internal_map_" .. name)
    remove("mmpbx", "incoming_map", "incoming_map_" .. name)
  end
  for _, item in ipairs(rows) do
    local base, cur, row = profile_path .. "@" .. item.name .. ".", item.current, item.row
    if cur.number ~= row.number then proxy.set(base .. "number", row.number) end
    if cur.enabled ~= row.enabled then proxy.set(base .. "enabled", row.enabled and "1" or "0") end
  end
  if new_row then
    local base = profile_path .. "@" .. new_row.name .. "."
    proxy.add(profile_path, new_row.name)
    proxy.set(base .. "network", internal_network)
    proxy.set(base .. "number", new_row.number)
    proxy.set(base .. "enabled", new_row.enabled and "1" or "0")
  end
  -- mmpbx maps
  for _, item in ipairs(rows) do
    local cur, row = item.current, item.row
    if cur.from ~= row.from then
      proxy.set("uci.mmpbx.internal_map.@internal_map_" .. item.name .. ".device", row.from)
    end
    if not list_equal(cur.ring, row.ring) then
      set_list("uci.mmpbx.incoming_map.@incoming_map_" .. item.name .. ".device.", row.ring)
    end
  end
  if new_row then
    local name = new_row.name
    proxy.add("uci.mmpbx.profile.", name)
    proxy.set("uci.mmpbx.profile.@" .. name .. ".config", "mmpbxinternalnet")
    proxy.add("uci.mmpbx.internal_map.", "internal_map_" .. name)
    proxy.set("uci.mmpbx.internal_map.@internal_map_" .. name .. ".profile", name)
    if new_row.from ~= "" then
      proxy.set("uci.mmpbx.internal_map.@internal_map_" .. name .. ".device", new_row.from)
    end
    proxy.add("uci.mmpbx.incoming_map.", "incoming_map_" .. name)
    proxy.set("uci.mmpbx.incoming_map.@incoming_map_" .. name .. ".profile", name)
    set_list("uci.mmpbx.incoming_map.@incoming_map_" .. name .. ".device.", new_row.ring)
  end
  proxy.apply()
  return nil, true
end

local errors, saved
if ngx.var.request_method == "POST" and ngx.req.get_post_args().action == "SAVE" then
  errors, saved = save(ngx.req.get_post_args())
end

local profiles = {}
for _, name in ipairs(profile_names()) do
  profiles[#profiles + 1] = read_profile(name)
end

local uri = ngx.var.uri
if ngx.var.args and string.len(ngx.var.args) > 0 then
  uri = uri .. "?" .. ngx.var.args
end
uri = html_escape(uri)

local function checkbox(name, checked)
  return '<input type="checkbox" name="' .. name .. '" value="1"' .. (checked and " checked" or "") .. '>'
end

local function device_select(name, selected)
  local html = { '<select name="' .. name .. '" class="span2"><option value="">-</option>' }
  for _, dev in ipairs(devices) do
    html[#html + 1] = '<option value="' .. html_escape(dev[1]) .. '"' .. (dev[1] == selected and " selected" or "") ..
      '>' .. html_escape(dev[2]) .. '</option>'
  end
  html[#html + 1] = '</select>'
  return table.concat(html)
end

local function ring_boxes(key, selected)
  local on = {}
  for _, dev in ipairs(selected) do
    on[dev] = true
  end
  local html = {}
  for _, dev in ipairs(devices) do
    html[#html + 1] = '<label class="inline" style="display:inline-block;margin-right:10px">' .. checkbox("ring_" .. key .. "_" .. dev[1], on[dev[1]]) ..
      html_escape(dev[2]) .. '</label>'
  end
  return table.concat(html)
end

local function row_html(key, number, enabled, ring, from, delete_cell)
  return '<tr><td><input type="text" class="span2" maxlength="32" name="number_' .. key .. '" value="' ..
    html_escape(number) .. '"></td><td>' .. checkbox("enabled_" .. key, enabled) .. '</td><td>' ..
    ring_boxes(key, ring) .. '</td><td>' .. device_select("from_" .. key, from) .. '</td><td>' ..
    delete_cell .. '</td></tr>'
end

local rows_html = {}
for _, profile in ipairs(profiles) do
  local key = profile.name:match("%d+$")
  rows_html[#rows_html + 1] = row_html(key, profile.number, profile.enabled, profile.ring, profile.from,
    checkbox("delete_" .. key, false))
end
rows_html[#rows_html + 1] = row_html("new", "", true, {}, "", T"New")

ngx.print( ui_helper.createHeader(T"Telephony", false, true) )
ngx.print('\
<div class="modal-body update">\
  ')
  local lp = require("web.lp")
  lp.setpath("/www/snippets/")
  lp.include("tabs-voice.lp")

  ngx.print(ui_helper.createMessages(message_helper.popMessages()))
  if errors then
    ngx.print(ui_helper.createAlertBlock(table.concat(errors, "<br>"), { alert = { class = "alert alert-error" } }))
  elseif saved then
    ngx.print(ui_helper.createAlertBlock(T"Saved.", { alert = { class = "alert alert-success" } }))
  end
  ngx.print('\
  <form class="form-horizontal" method="post" action="'); ngx.print( uri ); ngx.print('">\
    <fieldset id="mmpbx-internalcalls-tab"><legend>'); ngx.print( T"Internal Calls" ); ngx.print('</legend>\
    <table class="table table-striped" id="internalcalls">\
      <thead><tr><th>'); ngx.print( T"Number" ); ngx.print('</th><th>'); ngx.print( T"Enabled" );
  ngx.print('</th><th>'); ngx.print( T"Rings" ); ngx.print('</th><th>'); ngx.print( T"Calls from" );
  ngx.print('</th><th>'); ngx.print( T"Delete" ); ngx.print('</th></tr></thead>\
      <tbody>'); ngx.print( table.concat(rows_html) ); ngx.print('</tbody>\
    </table>\
    </fieldset>\
  </form>\
</div>\
<script>\
$(function () {\
    // main JS reveals the Save button only for inputs outside a table: this page is all table\
    $("#internalcalls input, #internalcalls select").on("change", function () {\
        $("#modal-no-change").fadeOut(300);\
        $("#modal-changes").delay(350).fadeIn(300);\
    });\
    $(\'#internalcalls input[type="text"]\').on("input", function () {\
        $("#modal-no-change").fadeOut(300);\
        $("#modal-changes").delay(350).fadeIn(300);\
    });\
});\
</script>\
\
'); ngx.print( ui_helper.createFooter() )

--pretranslated: do not change this file

-- Enable localization
gettext.textdomain('webui-voice')

local proxy = require ("datamodel")
local ui_helper = require("web.ui_helper")
local message_helper = require("web.uimessage_helper")
local html_escape = require("web.web").html_escape

local profile_path = "uci.mmpbxinternalnet.profile."
local internal_network = "internal_net"
local dev_config = { "mmpbxbrcmfxsdev", "mmpbxbrcmdectdev", "mmpbxdectdev", "mmpbxrvsipdev" }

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

local function section_names(path)
  local names = {}
  for _, entry in ipairs(proxy.getPN(path, true) or {}) do
    local name = plain(entry.path):match("%.@?([^%.]+)%.$")
    if name then
      names[#names + 1] = name
    end
  end
  return names
end

-- Internal profiles that mmpbx also knows: a profile in mmpbxinternalnet alone is not usable.
local function profile_names()
  local in_mmpbx, names = {}, {}
  for _, name in ipairs(section_names("uci.mmpbx.profile.")) do
    in_mmpbx[name] = true
  end
  for _, name in ipairs(section_names(profile_path)) do
    if name:match("^internal_profile_%d+$") and in_mmpbx[name] then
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

-- A failed write must not end in "Saved.": ok() records the failure of a datamodel call.
local failed = false
local function ok(result)
  if not result then
    failed = true
  end
  return result
end

local function set_list(path, values)
  proxy.del(path)
  for _, value in ipairs(values) do
    local index = ok(proxy.add(path))
    if index then
      ok(proxy.set(path .. "@" .. index .. ".value", value))
    end
  end
end

-- Creates the map section of a profile when mmpbx has none. Returns the section path.
local function ensure_map(kind, name)
  local section = kind .. "_" .. name
  local base = "uci.mmpbx." .. kind .. ".@" .. section .. "."
  if get_value(base .. "profile") == "" then
    ok(proxy.add("uci.mmpbx." .. kind .. ".", section))
    ok(proxy.set(base .. "profile", name))
  end
  return base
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
  local function key(list)
    local copy = { unpack(list) }
    table.sort(copy)
    return table.concat(copy, ",")
  end
  return key(a) == key(b)
end

-- Devices in a ring list that the page has no checkbox for (unknown, removed): a save keeps them.
local function unlisted(ring)
  local kept = {}
  for _, dev in ipairs(ring) do
    if not device_known[dev] then
      kept[#kept + 1] = dev
    end
  end
  return kept
end

-- A new internal profile gets the services of a reference profile: the lowest listed one
-- with an internal_map (else the lowest). Stock lists every internal profile in the
-- multi-profile service sections (CLIP, CLIR, HOLD, ...). Single-profile lists (DND) are per profile.
local function join_services(names, new_name)
  local reference = names[1]
  for _, name in ipairs(names) do
    if get_value("uci.mmpbx.internal_map.@internal_map_" .. name .. ".profile") ~= "" then
      reference = name
      break
    end
  end
  if not reference then
    return
  end
  for _, service in ipairs(section_names("uci.mmpbx.service.")) do
    local path = "uci.mmpbx.service.@" .. service .. ".profile."
    local list = get_list(path)
    local has_reference = false
    for _, name in ipairs(list) do
      has_reference = has_reference or name == reference
    end
    if #list > 1 and has_reference then
      list[#list + 1] = new_name
      set_list(path, list)
    end
  end
end

-- Both configs are written in one save with a single apply: mmpbxinternalnet
-- first, then mmpbx.
local function save(posted)
  local names = profile_names()
  local errors, used = {}, {}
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

  local rows = {}
  for _, name in ipairs(names) do
    rows[#rows + 1] = { name = name, row = read_row(name:match("%d+$")), current = read_profile(name) }
  end
  local new_row
  if (post("number_new") or "") ~= "" then
    new_row = read_row("new")
    new_row.name = "internal_profile_" .. free_n
  end
  if #errors > 0 then
    return errors
  end

  for _, item in ipairs(rows) do
    local base, cur, row = profile_path .. "@" .. item.name .. ".", item.current, item.row
    if cur.number ~= row.number then ok(proxy.set(base .. "number", row.number)) end
    if cur.enabled ~= row.enabled then ok(proxy.set(base .. "enabled", row.enabled and "1" or "0")) end
  end
  if new_row then
    local base = profile_path .. "@" .. new_row.name .. "."
    ok(proxy.add(profile_path, new_row.name))
    ok(proxy.set(base .. "network", internal_network))
    ok(proxy.set(base .. "number", new_row.number))
    ok(proxy.set(base .. "enabled", new_row.enabled and "1" or "0"))
  end
  -- mmpbx maps. An internal_map exists only while "Calls from" is set: the stock
  -- profiles without a device have none.
  local function write_maps(name, cur, row)
    if cur.from ~= row.from then
      if row.from == "" then
        ok(proxy.del("uci.mmpbx.internal_map.@internal_map_" .. name .. "."))
      else
        ok(proxy.set(ensure_map("internal_map", name) .. "device", row.from))
      end
    end
    local ring = { unpack(row.ring) }
    for _, dev in ipairs(unlisted(cur.ring)) do
      ring[#ring + 1] = dev
    end
    if not list_equal(cur.ring, ring) then
      set_list(ensure_map("incoming_map", name) .. "device.", ring)
    elseif cur.new then
      ensure_map("incoming_map", name)
    end
  end
  for _, item in ipairs(rows) do
    write_maps(item.name, item.current, item.row)
  end
  if new_row then
    local name = new_row.name
    ok(proxy.add("uci.mmpbx.profile.", name))
    ok(proxy.set("uci.mmpbx.profile.@" .. name .. ".config", "mmpbxinternalnet"))
    write_maps(name, { from = "", ring = {}, new = true }, new_row)
    join_services(names, name)
  end
  if failed then
    return { T"Error while saving changes" }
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

local function row_html(key, number, enabled, ring, from, placeholder)
  return '<tr><td><input type="text" class="span2" maxlength="32" name="number_' .. key .. '" value="' ..
    html_escape(number) .. '"' .. (placeholder and ' placeholder="' .. html_escape(placeholder) .. '"' or "") ..
    '></td><td>' .. checkbox("enabled_" .. key, enabled) .. '</td><td>' ..
    ring_boxes(key, ring) .. '</td><td>' .. device_select("from_" .. key, from) .. '</td></tr>'
end

local rows_html = {}
for _, profile in ipairs(profiles) do
  local key = profile.name:match("%d+$")
  rows_html[#rows_html + 1] = row_html(key, profile.number, profile.enabled, profile.ring, profile.from)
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
  ngx.print('</th><th>'); ngx.print( T"Rings" ); ngx.print('</th><th>'); ngx.print( T"Calls from" ); ngx.print('</th></tr></thead>\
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

--pretranslated: do not change this file

-- Enable localization
gettext.textdomain('webui-voice')

local proxy = require ("datamodel")
local ui_helper = require("web.ui_helper")
local message_helper = require("web.uimessage_helper")
local html_escape = require("web.web").html_escape

local profile_path = "uci.mmpbxinternalnet.profile."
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

-- Older firmware uses anonymous sections such as @incoming_map[2].
-- Keep the actual Transformer path for each profile.
local function map_paths(path)
  local paths = {}
  for _, entry in ipairs(proxy.get(path) or {}) do
    if entry.param == "profile" then
      paths[plain(entry.value)] = plain(entry.path)
    end
  end
  return paths
end

local incoming = map_paths("uci.mmpbx.incoming_map.")
local internal = map_paths("uci.mmpbx.internal_map.")

local function read_profile(name)
  return {
    name = name,
    number = get_value(profile_path .. "@" .. name .. ".number"),
    enabled = get_value(profile_path .. "@" .. name .. ".enabled") ~= "0",
    ring = incoming[name] and get_list(incoming[name] .. "device.") or {},
    from = internal[name] and get_value(internal[name] .. "device") or "",
  }
end

-- The whole form goes to the rpc.mmpbx.internalcalls mapping in one proxy.set: transformer runs it
-- as one transaction: when any write fails the mapping reverts both configs (mmpbx, mmpbxinternalnet)
-- and the transformer drops the queued restart.
-- Rows are "profile|number|enabled|calls from|ring devices" joined by ";"; the mapping validates them again.
-- The ring is the ticked devices plus the devices of the current ring that this page cannot show.
local function save(posted)
  local names = profile_names()
  local errors, used, payload = {}, {}, {}

  local function post(field)
    return plain(posted[field])
  end

  local function add_row(name, key, current_ring)
    local number = post("number_" .. key) or ""
    local from = post("from_" .. key) or ""
    local ring = {}
    for _, dev in ipairs(devices) do
      if post("ring_" .. key .. "_" .. dev[1]) == "1" then
        ring[#ring + 1] = dev[1]
      end
    end
    for _, dev in ipairs(current_ring) do
      if not device_known[dev] then
        ring[#ring + 1] = dev
      end
    end
    if not number_valid(number) then
      errors[#errors + 1] = T"Number must contain only digits, * and #, at most 32 characters."
    elseif used[number] then
      errors[#errors + 1] = T"Number must be unique: " .. html_escape(number)
    end
    used[number] = true
    if not device_valid(from) then
      errors[#errors + 1] = T"Invalid device."
    end
    payload[#payload + 1] = table.concat({ name, number, post("enabled_" .. key) == "1" and "1" or "0", from,
      table.concat(ring, ",") }, "|")
  end

  for _, name in ipairs(names) do
    add_row(name, name:match("%d+$"), read_profile(name).ring)
  end
  if (post("number_new") or "") ~= "" then
    add_row("new", "new", {})
  end
  if #errors > 0 then
    return errors
  end
  if #payload == 0 then
    return nil, true
  end

  local ok, msg = proxy.set({ ["rpc.mmpbx.internalcalls.save"] = table.concat(payload, ";") })
  if not ok then
    if type(msg) == "table" and msg[1] then
      ngx.log(ngx.ERR, "internal calls set failed: " .. tostring(msg[1].errmsg))
    end
    return { T"Error while saving changes" }
  end
  ok, msg = proxy.apply()
  if not ok then
    ngx.log(ngx.ERR, "internal calls apply failed: " .. tostring(msg))
    return { T"Error while applying changes" }
  end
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

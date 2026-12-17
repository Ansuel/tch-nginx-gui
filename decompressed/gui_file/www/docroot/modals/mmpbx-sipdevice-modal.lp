--pretranslated: do not change this file

-- Enable localization
gettext.textdomain('webui-voice')

local proxy = require ("datamodel")
local ui_helper = require("web.ui_helper")
local post_helper = require("web.post_helper")
local content_helper = require("web.content_helper")
local message_helper = require("web.uimessage_helper")
local html_escape = require("web.web").html_escape

local sipdev_path = "uci.mmpbxrvsipdev.device."
-- table paths of named sections end in ".@.": content_helper builds "@<name>" paths only then
local sipdev_table_path = sipdev_path .. "@."
local max_devices = 10

local function read_first_line(path)
  local file = io.open(path, "r")
  if not file then
    return nil
  end
  local line = file:read("*l")
  file:close()
  return line
end

local function file_exists(path)
  local file = io.open(path, "r")
  if file then
    file:close()
    return true
  end
  return false
end

-- Same facts as the gate in mmpbxSipdevApply.sh; the script stays the authority.
local function plugin_supported()
  local release = read_first_line("/proc/sys/kernel/osrelease") or ""
  return release:sub(1, 6) == "4.1.52"
    and file_exists("/usr/share/modgui/mmpbxrvsipdev/libmmpbxrvsipdev.so")
    and file_exists("/usr/lib/librv_b2b.so")
    and file_exists("/usr/lib/librv_sips.so")
    and file_exists("/usr/lib/librv_sip.so")
    and not file_exists("/rom/usr/lib/mmpbx/libmmpbxrvsipdev.so")
end

local function load_content(params)
  local content = {}
  for k, v in pairs(params) do
    content[k] = v
  end
  content_helper.getExactContent(content)
  return content
end

local posted = {}
if ngx.var.request_method == "POST" then
  posted = ngx.req.get_post_args()
end

local switch_params = {
  mmpbx_sipdev = "uci.modgui.var.mmpbx_sipdev",
}
local switch_valid = {
  mmpbx_sipdev = post_helper.validateBoolean,
}
local supported = plugin_supported()
local switch_content, switch_helpmsg = load_content(switch_params), {}
-- The footer Save button posts every field of the modal at once. A save that
-- changes the switch writes only the switch: its commit restarts mmpbxd, and a
-- server write in the same save would restart it a second time (sync).
local switch_changed = supported and posted.action == "SAVE" and posted.mmpbx_sipdev ~= nil
  and (posted.mmpbx_sipdev == "1") ~= (switch_content.mmpbx_sipdev == "1")
if switch_changed then
  switch_content, switch_helpmsg = post_helper.handleQuery(switch_params, switch_valid)
end
local sipdev_enabled = supported and switch_content.mmpbx_sipdev == "1"

local server_params = {
  user_friendly_name = "uci.mmpbxrvsipdev.sip_server.user_friendly_name",
  interface = "uci.mmpbxrvsipdev.sip_server.interface",
  registrar_port = "uci.mmpbxrvsipdev.sip_server.registrar_port",
  tcp_support = "uci.mmpbxrvsipdev.sip_server.tcp_support",
  registrar_auth = "uci.mmpbxrvsipdev.sip_server.registrar_auth",
  domain = "uci.mmpbxrvsipdev.sip_server.domain",
  x_reason_answered = "uci.mmpbxrvsipdev.sip_server.x_reason_answered",
  media_timeout = "uci.mmpbxrvsipdev.sip_server.media_timeout",
  realtime_qos_field = "uci.mmpbxrvsipdev.sip_server.realtime_qos_field",
  realtime_qos_value = "uci.mmpbxrvsipdev.sip_server.realtime_qos_value",
  sip_qos_field = "uci.mmpbxrvsipdev.sip_server.sip_qos_field",
  sip_qos_value = "uci.mmpbxrvsipdev.sip_server.sip_qos_value",
  tcp_keepalive_time = "uci.mmpbxrvsipdev.sip_server.tcp_keepalive_time",
  tcp_keepalive_intvl = "uci.mmpbxrvsipdev.sip_server.tcp_keepalive_intvl",
  tcp_keepalive_probes = "uci.mmpbxrvsipdev.sip_server.tcp_keepalive_probes",
  trace_level = "uci.mmpbxrvsipdev.global.trace_level",
  radvision_trace_level = "uci.mmpbxrvsipdev.global.radvision_trace_level",
}

local function label_valid(value)
  if type(value) ~= "string" and not string.istainted(value) then
    return nil, T"Received a non string value."
  end
  if not string.match(value, "^[%w_%-]+$") or #value > 63 then
    return nil, T"Invalid input."
  end
  return true
end

local number = post_helper.getValidateNumberInRange(0, 2147483647)
local server_valid = {
  user_friendly_name = post_helper.getValidateStringLengthInRange(1, 63),
  interface = post_helper.validateUciName,
  registrar_port = post_helper.validateStringIsPort,
  tcp_support = post_helper.validateBoolean,
  registrar_auth = post_helper.validateBoolean,
  domain = post_helper.getValidateStringLengthInRange(1, 253),
  x_reason_answered = post_helper.getOptionalValidation(post_helper.getValidateStringLengthInRange(1, 63)),
  media_timeout = number,
  realtime_qos_field = label_valid,
  realtime_qos_value = label_valid,
  sip_qos_field = label_valid,
  sip_qos_value = label_valid,
  tcp_keepalive_time = number,
  tcp_keepalive_intvl = number,
  tcp_keepalive_probes = number,
  trace_level = post_helper.getValidateNumberInRange(0, 4),
  radvision_trace_level = post_helper.getValidateNumberInRange(0, 4),
}

local server_content, server_helpmsg = {}, {}
if sipdev_enabled then
  if switch_changed then
    server_content = load_content(server_params)
  else
    server_content, server_helpmsg = post_helper.handleQuery(server_params, server_valid)
  end
end

-- Device table: section name -> user name, in the order the plugin indexes them.
local device_names = {}
local device_users = {}
if sipdev_enabled then
  for _, entry in ipairs(proxy.getPN(sipdev_path, true) or {}) do
    -- tainted values do not match plain table keys: untaint the path before using the name as a key
    local path = string.istainted(entry.path) and string.untaint(entry.path) or entry.path
    local name = path:match("%.@?([^%.]+)%.$")
    if name then
      device_names[#device_names + 1] = name
      local user = proxy.get(path .. "user_name")
      device_users[name] = user and user[1] and user[1].value or ""
    end
  end
end

-- First free name sip_dev_0 .. sip_dev_9: the plugin refuses more than 10 devices.
local free_name
for i = 0, max_devices - 1 do
  local candidate = "sip_dev_" .. i
  if device_users[candidate] == nil then
    free_name = candidate
    break
  end
end

local function validate_user_name(value)
  if type(value) ~= "string" and not string.istainted(value) then
    return nil, T"Received a non string value."
  end
  if posted.action == "TABLE-ADD" and not free_name then
    return nil, T"At most 10 extensions are supported."
  end
  if value == "" or string.match(value, "%s") then
    return nil, T"User name must not be empty or contain spaces."
  end
  return true
end

local function validate_uri(value)
  if type(value) ~= "string" and not string.istainted(value) then
    return nil, T"Received a non string value."
  end
  if not string.match(value, "^%d+$") then
    return nil, T"Uri must contain digits only."
  end
  return true
end

-- An empty password on edit keeps the stored one; a new extension needs one.
local function validate_password(value, object, key)
  -- "********" is the dummy the password input shows for a value sent back
  if value == "" or value == "********" then
    if posted.action == "TABLE-ADD" then
      return nil, T"Password must not be empty."
    end
    object[key] = nil
  end
  return true
end

local sipdev_columns = {
  {
    header = T"User Name",
    name = "user_name",
    param = "user_name",
    type = "text",
    unique = true,
    attr = { input = { class = "span2", maxlength = "63" } },
  },
  {
    header = T"Uri",
    name = "uri",
    param = "uri",
    type = "text",
    attr = { input = { class = "span2", maxlength = "32" } },
  },
  {
    header = T"Name",
    name = "ext_name", -- must differ from the server form field user_friendly_name
    param = "user_friendly_name",
    type = "text",
    attr = { input = { class = "span2", maxlength = "63" } },
  },
  {
    header = T"Password",
    name = "password",
    param = "password",
    type = "password",
    attr = { input = { class = "span2", maxlength = "128", placeholder = T"unchanged" } },
  },
  {
    header = T"Enabled",
    name = "enabled",
    param = "enabled",
    type = "switch",
    default = "1",
  },
}
local password_column = 4
local user_name_column = 1

local sipdev_options = {
  tableid = "sipdev",
  basepath = sipdev_table_path,
  canAdd = true,
  canEdit = true,
  canDelete = true,
  addNamedObject = true,
  objectName = free_name,
  maxEntries = max_devices,
  createMsg = T"Add Extension",
}

local sipdev_valid = {
  user_name = validate_user_name,
  uri = validate_uri,
  ext_name = post_helper.getValidateStringLengthInRange(1, 63),
  password = validate_password,
  enabled = post_helper.validateBoolean,
}

local sipdev_data, sipdev_helpmsg = {}, nil
if sipdev_enabled and not switch_changed then
  sipdev_data, sipdev_helpmsg = post_helper.handleTableQuery(sipdev_columns, sipdev_options, nil, nil, sipdev_valid)
elseif sipdev_enabled then
  -- same request that changed the switch: show the stored table, write nothing
  sipdev_data = content_helper.loadTableData(sipdev_table_path, sipdev_columns, nil, nil)
end

-- Status columns are added after the table handler: they are not UCI parameters.
local function status_of(user_name)
  for _, name in ipairs(device_names) do
    if device_users[name] == user_name then
      local base = "rpc.mmpbx.rvsipdev.@" .. name .. "."
      local rpc = proxy.get(base .. "registered", base .. "clientAddress",
                            "rpc.mmpbx.device.@" .. name .. ".profileUsable") or {}
      return rpc[1] and rpc[1].value or "", rpc[2] and rpc[2].value or "", rpc[3] and rpc[3].value or ""
    end
  end
  return "", "", ""
end

-- a failed add stores the typed password as the column default: do not echo it
sipdev_columns[password_column].default = ""
for _, row in ipairs(sipdev_data) do
  -- never send the stored password to the browser
  row[password_column] = ""
  local registered, address, usable = status_of(row[user_name_column])
  row[#row + 1] = registered
  row[#row + 1] = address
  row[#row + 1] = usable
end
if sipdev_enabled then
  sipdev_columns[#sipdev_columns + 1] = { header = T"Registered", name = "registered", type = "label" }
  sipdev_columns[#sipdev_columns + 1] = { header = T"Client Address", name = "clientaddress", type = "label" }
  sipdev_columns[#sipdev_columns + 1] = { header = T"Usable", name = "usable", type = "label" }
end

local uri = ngx.var.uri
if ngx.var.args and string.len(ngx.var.args) > 0 then
  uri = uri .. "?" .. ngx.var.args
end
uri = html_escape(uri)

local function field(desc, name, content, helpmsg, attr)
  return ui_helper.createInputText(desc, name, content[name], attr or { input = { class = "span2" } }, helpmsg[name])
end

local function toggle(desc, name, content, helpmsg)
  return ui_helper.createSwitch(desc, name, content[name], nil, helpmsg[name])
end

ngx.print( ui_helper.createHeader(T"Telephony", false, true) )
ngx.print('\
<div class="modal-body update">\
  ')
  local lp = require("web.lp")
  lp.setpath("/www/snippets/")
  lp.include("tabs-voice.lp")

  ngx.print(ui_helper.createMessages(message_helper.popMessages()))

  if not supported then
    ngx.print(ui_helper.createAlertBlock(
      T"SIP extensions are not supported on this firmware: the required SIP libraries are missing or the kernel is not supported.",
      { alert = { class = "alert alert-error" } }))
  else
    local platform = load_content({
      board = "uci.env.rip.board_mnemonic",
      firmware = "uci.env.var.friendly_sw_version_activebank",
    })
    local firmware = tostring(platform.firmware or "")
    if platform.board ~= "VBNT-S" or not (firmware == "19.4.0969" or firmware:match("^19%.4%.0969[-_]")) then
      ngx.print(ui_helper.createAlertBlock(
        T"SIP extensions have only been tested on the DGA4132 with firmware 19.4.0969. Enabling them on other versions may interrupt phone service.",
        { alert = { class = "alert alert-warning" } }))
    end
    ngx.print('\
  <form class="form-horizontal" method="post" action="'); ngx.print( uri ); ngx.print('">\
	<fieldset id="mmpbx-sipdevice-switch">\
	    <legend>'); ngx.print( T"SIP Extensions" ); ngx.print('</legend>')
    ngx.print(ui_helper.createSwitch(T"Enable SIP extensions", "mmpbx_sipdev", switch_content.mmpbx_sipdev, nil, switch_helpmsg.mmpbx_sipdev))
    ngx.print('</fieldset>')

    if sipdev_enabled then
      ngx.print('<fieldset id="mmpbx-sipdevice-server"><legend>' .. T"SIP Server" .. '</legend>')
      ngx.print(field(T"Name", "user_friendly_name", server_content, server_helpmsg))
      ngx.print(field(T"Interface", "interface", server_content, server_helpmsg))
      ngx.print(field(T"Port", "registrar_port", server_content, server_helpmsg, { input = { class = "span1", maxlength = "5" } }))
      ngx.print(toggle(T"TCP support", "tcp_support", server_content, server_helpmsg))
      ngx.print(toggle(T"Require authentication", "registrar_auth", server_content, server_helpmsg))
      ngx.print(field(T"Domain", "domain", server_content, server_helpmsg))
      ngx.print(field(T"X-Reason answered", "x_reason_answered", server_content, server_helpmsg, { input = { class = "span2", maxlength = "63" } }))
      ngx.print(field(T"Media timeout (ms)", "media_timeout", server_content, server_helpmsg))
      ngx.print(field(T"Media QoS field", "realtime_qos_field", server_content, server_helpmsg))
      ngx.print(field(T"Media QoS value", "realtime_qos_value", server_content, server_helpmsg))
      ngx.print(field(T"SIP QoS field", "sip_qos_field", server_content, server_helpmsg))
      ngx.print(field(T"SIP QoS value", "sip_qos_value", server_content, server_helpmsg))
      ngx.print(field(T"TCP keepalive time (s)", "tcp_keepalive_time", server_content, server_helpmsg))
      ngx.print(field(T"TCP keepalive interval (s)", "tcp_keepalive_intvl", server_content, server_helpmsg))
      ngx.print(field(T"TCP keepalive probes", "tcp_keepalive_probes", server_content, server_helpmsg))
      ngx.print(field(T"Trace level", "trace_level", server_content, server_helpmsg, { input = { class = "span1" } }))
      ngx.print(field(T"Radvision trace level", "radvision_trace_level", server_content, server_helpmsg, { input = { class = "span1" } }))
      ngx.print('</fieldset>')
      ngx.print('<fieldset id="mmpbx-sipdevice-tab"><legend>' .. T"Extensions" .. '</legend>')
      ngx.print(ui_helper.createTable(sipdev_columns, sipdev_data, sipdev_options, nil, sipdev_helpmsg))
      ngx.print('</fieldset>')
    end
    ngx.print('</form>')
  end

ngx.print('\
</div>\
\
'); ngx.print( ui_helper.createFooter() )

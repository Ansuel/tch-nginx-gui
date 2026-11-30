local lfs = require("lfs")
local uci = require("uci")
local ubus = require("ubus")
local M = {}

local fields = {"enabled", "apply", "controller", "bridge", "uplink", "ap_iface",
                "radio_iface", "channel", "operating_class", "tx_power"}

local package_name = "easymesh_agent"
local service_name = "easymesh-agent"
local service = "/etc/init.d/" .. service_name
local agent = "/usr/sbin/easymesh-agent"
local builtin = "/usr/libexec/easymesh-apply"

function M.available()
  if lfs.attributes(agent, "mode") ~= "file" or lfs.attributes(service, "mode") ~= "file" then
    return false
  end
  for _, path in ipairs({"/usr/bin/multiap_agent", "/usr/sbin/multiap_agent",
                        "/usr/bin/multiap_controller", "/usr/sbin/multiap_controller"}) do
    if lfs.attributes(path, "mode") == "file" then return false end
  end
  return true
end

local function running()
  local connection = ubus.connect()
  if not connection then return false end
  local state = connection:call("service", "list", {name = service_name})
  connection:close()
  local entry = state and state[service_name]
  for _, instance in pairs(entry and entry.instances or {}) do
    if instance.running == true then return true end
  end
  return false
end

function M.status()
  if not M.available() then return {} end
  local config = uci.cursor():get_all(package_name, "agent") or {}
  local result = {running = running(), bridge = "br-lan", enabled = "0", apply = "0"}
  for _, name in ipairs(fields) do
    if type(config[name]) == "string" then result[name] = config[name] end
  end
  return result
end

local function interface(name)
  return #name > 0 and #name < 16 and name:match("^[%w_][%w_.-]*$") ~= nil
end

local function validate(input)
  if type(input) ~= "table" then return nil end
  local result = {}
  for _, key in ipairs(fields) do
    local value = input[key]
    if type(value) ~= "string" or #value > 32 then return nil end
    result[key] = value:match("^%s*(.-)%s*$")
  end
  if (result.enabled ~= "0" and result.enabled ~= "1") or
     (result.apply ~= "0" and result.apply ~= "1") then return nil end
  for _, key in ipairs({"bridge", "uplink", "ap_iface", "radio_iface"}) do
    if result[key] ~= "" and not interface(result[key]) then return nil end
  end
  if result.controller ~= "" and not result.controller:match("^%x%x:%x%x:%x%x:%x%x:%x%x:%x%x$") then
    return nil
  end
  for _, key in ipairs({"channel", "operating_class", "tx_power"}) do
    if result[key] ~= "" and not result[key]:match("^%d%d?%d?$") then return nil end
  end
  if result.enabled == "1" then
    for _, key in ipairs(fields) do
      if key ~= "radio_iface" and result[key] == "" then return nil end
    end
  end
  return result
end

local function execute(command)
  local ok = os.execute(command .. " >/dev/null 2>&1")
  return ok == 0 or ok == true
end

local function quote(value)
  return "'" .. value:gsub("'", "'\\''") .. "'"
end

local function preflight(cursor, config)
  if config.enabled ~= "1" then return true end
  local backend = cursor:get(package_name, "agent", "backend") or "technicolor-uci"
  local cmd = agent .. " -n"
  local options = {c = "controller", b = "bridge", u = "uplink", a = "ap_iface",
                   C = "channel", O = "operating_class", P = "tx_power"}
  for option, key in pairs(options) do
    cmd = cmd .. " -" .. option .. " " .. quote(config[key])
  end
  if config.radio_iface ~= "" then cmd = cmd .. " -r " .. quote(config.radio_iface) end
  if config.apply == "1" then
    local lan
    cursor:foreach("network", "interface", function(entry)
      if entry.type == "bridge" and ("br-" .. entry[".name"] == config.bridge or
          entry.device == config.bridge) then lan = entry[".name"] end
    end)
    local dhcp_off = false
    cursor:foreach("dhcp", "dhcp", function(entry)
      if entry.interface == lan and lan then
        dhcp_off = entry.ignore == "1" and entry.ra == "disabled" and
          entry.dhcpv6 == "disabled" and entry.ndp == "disabled"
      end
    end)
    if not dhcp_off then
      return nil, "Disable DHCP, DHCPv6, router advertisements and NDP for the selected LAN bridge first."
    end
    if backend == "technicolor-uci" then
      backend = builtin
      if not execute(backend .. " " .. quote(config.ap_iface) .. " " .. quote(config.bridge) .. " --check") then
        return nil, "The selected AP is unavailable or uses an unsupported wireless layout."
      end
    end
    cmd = cmd .. " -x " .. quote(backend)
  end
  if not execute(cmd) then
    return nil, "Check the controller MAC, bridge, interfaces and radio settings."
  end
  return true
end

function M.save(input)
  if not M.available() then return nil, "The EasyMesh agent is unavailable." end
  local config = validate(input)
  if not config then return nil, "Invalid or incomplete EasyMesh configuration." end
  local cursor = uci.cursor()
  local previous = cursor:get_all(package_name, "agent")
  if not previous then return nil, "The EasyMesh configuration is missing." end
  local ready, message = preflight(cursor, config)
  if not ready then return nil, message end

  local was_running = running()
  local boot = "/etc/rc.d/S99" .. service_name
  local was_enabled = lfs.symlinkattributes(boot, "mode") == "link"
  local unchanged = true
  for _, key in ipairs(fields) do
    if (previous[key] or "") ~= config[key] then unchanged = false end
  end
  local enabled = config.enabled == "1"
  if unchanged and enabled == was_running and enabled == was_enabled then return true end

  local function update(values)
    local writer = uci.cursor()
    for _, key in ipairs(fields) do
      if values[key] and values[key] ~= "" then
        if not writer:set(package_name, "agent", key, values[key]) then return false end
      elseif writer:get(package_name, "agent", key) then
        if not writer:delete(package_name, "agent", key) then return false end
      end
    end
    return writer:commit(package_name)
  end

  if not update(config) then return nil, "Unable to save the EasyMesh configuration." end
  local stopped = not was_running or execute(service .. " stop")
  local applied
  if enabled then
    applied = stopped and execute(service .. " enable") and execute(service .. " start") and running()
  else
    applied = stopped and execute(service .. " disable")
  end
  if applied then return true end

  execute(service .. " stop")
  local restored = update(previous)
  restored = execute(service .. (was_enabled and " enable" or " disable")) and restored
  if was_running and restored then restored = execute(service .. " start") and running() end
  if not restored then return nil, "EasyMesh could not start and its previous settings could not be restored." end
  return nil, "EasyMesh could not start. Previous settings were restored."
end

return M

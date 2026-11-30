#!/usr/bin/lua

local uci = require("uci")
local ubus = require("ubus")
local live = "/etc/config/wireless"
local lock = "/tmp/easymesh-agent-wifi.lock"
local ap_iface, bridge, mode = arg[1], arg[2], arg[3]

local function file_contents(path)
    local file = assert(io.open(path, "rb"))
    local content = assert(file:read("*a"))
    file:close()
    return content
end

local function run(command)
    return os.execute(command .. " >/dev/null 2>&1") == 0
end

local function reload()
    return run("/etc/init.d/hostapd reload")
        and run([[ubus send config '{"reload":"wireless"}']])
end

local function sections(cursor)
    local ifaces, aps = {}, {}
    cursor:foreach("wireless", "wifi-iface", function(section)
        if section[".name"] == ap_iface or section.ifname == ap_iface then
            ifaces[#ifaces + 1] = section
        end
    end)
    assert(#ifaces == 1)
    local iface = ifaces[1]
    assert(iface.mode == "ap" and iface.state == "1"
        and iface.device and cursor:get("wireless", iface.device) == "wifi-device")
    cursor:foreach("wireless", "wifi-ap", function(section)
        if section.iface == iface[".name"] or section.iface == ap_iface then
            aps[#aps + 1] = section[".name"]
        end
    end)
    assert(#aps == 1)
    return iface[".name"], aps[1]
end

local function runtime(connection, ap)
    local wireless = connection:call("wireless.ssid", "get", {name = ap_iface})
    local security = connection:call("wireless.accesspoint.security", "get", {name = ap})
    return wireless and wireless[ap_iface], security and security[ap]
end

local function runtime_matches(connection, ap, ssid, key)
    local wireless, security = runtime(connection, ap)
    if not wireless or not security or tostring(wireless.oper_state) ~= "1"
        or wireless.ssid ~= ssid or security.mode ~= "wpa2-psk" then
        return false
    end
    if #key == 64 then
        return (security.wpa_preshared_key or ""):lower() == key:lower()
    end
    return security.wpa_psk_passphrase == key
end

local function wait_for_runtime(connection, ap, ssid, key)
    for _ = 1, 15 do
        if runtime_matches(connection, ap, ssid, key) then
            return true
        end
        run("sleep 1")
    end
    return false
end

local function read_profile()
    local lengths = assert(io.stdin:read(2))
    local ssid_len, key_len = lengths:byte(1, 2)
    assert(ssid_len and ssid_len > 0 and ssid_len <= 32)
    assert(key_len and key_len >= 8 and key_len <= 64)
    local payload = assert(io.stdin:read(ssid_len + key_len))
    assert(#payload == ssid_len + key_len and io.stdin:read(1) == nil)
    local ssid, key = payload:sub(1, ssid_len), payload:sub(ssid_len + 1)
    assert(not ssid:find("[%z\1-\31\127]") and not key:find("[^ -~]"))
    assert(#key < 64 or key:match("^%x+$"))
    return ssid, key
end

local stage, published, preserve_stage, original, updated
local function apply()
    local ssid, key = read_profile()
    local command = assert(io.popen("umask 077; mktemp -d /etc/config/.easymesh-agent.XXXXXX"))
    stage = command:read("*l")
    command:close()
    assert(stage and stage:match("^/etc/config/%.easymesh%-agent%.%w+$"))
    assert(run("mkdir " .. stage .. "/delta"))
    original = file_contents(live)
    assert(run("cp -p " .. live .. " " .. stage .. "/original"))
    assert(run("cp -p " .. stage .. "/original " .. stage .. "/wireless"))
    assert(file_contents(stage .. "/original") == original)

    local cursor = uci.cursor(stage, stage .. "/delta")
    local iface, ap = sections(cursor)
    local previous_ssid = cursor:get("wireless", iface, "ssid")
    local previous_mode = cursor:get("wireless", ap, "security_mode")
    local previous_key = cursor:get("wireless", ap, "wpa_psk_key")
    if previous_ssid ~= ssid or previous_mode ~= "wpa2-psk" or previous_key ~= key then
        assert(cursor:set("wireless", iface, "ssid", ssid))
        assert(cursor:set("wireless", ap, "security_mode", "wpa2-psk"))
        assert(cursor:set("wireless", ap, "wpa_psk_key", key))
        assert(cursor:commit("wireless"))
    end
    assert(cursor:get("wireless", iface, "ssid") == ssid)
    assert(cursor:get("wireless", ap, "security_mode") == "wpa2-psk")
    assert(cursor:get("wireless", ap, "wpa_psk_key") == key)
    assert(run("chmod 600 " .. stage .. "/wireless"))
    updated = file_contents(stage .. "/wireless")
    if mode == "--stage-only" then
        assert(file_contents(live) == original)
        return
    end

    local connection = assert(ubus.connect())
    if original == updated and runtime_matches(connection, ap, ssid, key) then
        return
    end
    local pending = assert(io.popen("uci -q changes wireless 2>/dev/null"))
    local delta = pending:read("*a")
    pending:close()
    assert(delta == "" and file_contents(live) == original)
    assert(os.rename(stage .. "/wireless", live))
    published = true
    assert(reload() and wait_for_runtime(connection, ap, ssid, key))
end

local function interface_name(name)
    return name and #name > 0 and #name < 16 and name:sub(1, 1) ~= "." and name:match("^[%w_.-]+$")
end

if not interface_name(ap_iface) or not interface_name(bridge) or arg[4]
    or (mode and mode ~= "--check" and mode ~= "--stage-only")
    or not run("test -e /sys/class/net/" .. bridge .. "/brif/" .. ap_iface) then
    io.stderr:write("Invalid EasyMesh fronthaul interface or bridge\n")
    os.exit(1)
end

if mode == "--check" then
    local ok = pcall(function()
        local _, ap = sections(uci.cursor())
        local wireless, security = runtime(assert(ubus.connect()), ap)
        assert(wireless and tostring(wireless.oper_state) == "1" and security)
        assert(run("test -x /etc/init.d/hostapd"))
    end)
    if not ok then
        io.stderr:write("Unsupported Technicolor UCI/ubus wireless layout or inactive AP\n")
    end
    os.exit(ok and 0 or 1)
end

if not run("mkdir -m 700 " .. lock) then
    io.stderr:write("EasyMesh wireless update already running\n")
    os.exit(1)
end

local ok = pcall(apply)
if not ok and published then
    local restored = pcall(function()
        assert(file_contents(live) == updated)
        assert(os.rename(stage .. "/original", live))
        assert(reload())
    end)
    if not restored then
        preserve_stage = true
        io.stderr:write("EasyMesh rollback needs manual recovery in ", stage, "\n")
    end
end
if stage and stage:match("^/etc/config/%.easymesh%-agent%.%w+$") and not preserve_stage then
    run("rm -rf " .. stage)
end
run("rmdir " .. lock)
if not ok then
    io.stderr:write("EasyMesh wireless transaction failed\n")
    os.exit(1)
end

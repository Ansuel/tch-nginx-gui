-- Exercise the read-only adapter check with interface names from another layout.
local helper = assert(arg[1])
local cases = {
    {name = "runtime name differs from UCI section", result = 0},
    {name = "ambiguous interface", duplicate = true, result = 1},
    {name = "wrong bridge", no_bridge = true, result = 1},
}

for _, test in ipairs(cases) do
    local exit = {}
    local environment = setmetatable({
        arg = {"vap-home.2", "br-home", "--check"},
        os = {
            execute = function(command)
                if command == "test -e /sys/class/net/br-home/brif/vap-home.2 >/dev/null 2>&1" then
                    return test.no_bridge and 1 or 0
                end
                assert(command == "test -x /etc/init.d/hostapd >/dev/null 2>&1")
                return 0
            end,
            exit = function(code)
                exit.code = code
                error(exit)
            end,
        },
        io = {stderr = {write = function() end}},
        require = function(module)
            if module == "uci" then
                return {cursor = function()
                    return {
                        get = function(_, config, section)
                            assert(config == "wireless" and section == "physlot_7")
                            return "wifi-device"
                        end,
                        foreach = function(_, config, typ, visitor)
                            assert(config == "wireless")
                            if typ == "wifi-iface" then
                                visitor({[".name"] = "ssid_home", ifname = "vap-home.2",
                                    mode = "ap", state = "1", device = "physlot_7"})
                                if test.duplicate then
                                    visitor({[".name"] = "backup_home", ifname = "vap-home.2"})
                                end
                            else
                                assert(typ == "wifi-ap")
                                visitor({[".name"] = "security_home", iface = "ssid_home"})
                            end
                        end,
                    }
                end}
            end
            assert(module == "ubus")
            return {connect = function()
                return {call = function(_, name, method, options)
                    assert(method == "get")
                    if name == "wireless.ssid" then
                        assert(options.name == "vap-home.2")
                        return {["vap-home.2"] = {oper_state = 1}}
                    end
                    assert(name == "wireless.accesspoint.security" and options.name == "security_home")
                    return {security_home = {}}
                end}
            end}
        end,
    }, {__index = _G})
    local chunk
    if setfenv then
        chunk = assert(loadfile(helper))
        setfenv(chunk, environment)
    else
        chunk = assert(loadfile(helper, "t", environment))
    end
    local ok, error_value = pcall(chunk)
    assert(not ok and error_value == exit and exit.code == test.result, test.name)
end
print("Generic fronthaul mapping checks passed")

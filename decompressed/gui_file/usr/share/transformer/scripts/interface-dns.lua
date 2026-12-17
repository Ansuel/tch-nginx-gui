local function readInterfaceDns()
    local servers = {}
    local ok, ubus = pcall(require, "ubus")
    if not ok then return servers end
    local conn = ubus.connect()
    if not conn then return servers end
    local success, dump = pcall(conn.call, conn, "network.interface", "dump", {})
    conn:close()
    if not success or not dump then return servers end

    for _, iface in ipairs(dump.interface or {}) do
        local name = iface.interface
        if iface.up and name and name:match("^[%w_%.%-]+$") then
            -- netifd moves peer DNS here when manual servers override it.
            local peer = (iface.inactive or {})["dns-server"] or {}
            local addresses = #peer > 0 and peer or iface["dns-server"] or {}
            local seen, list = {}, {}
            for _, ip in ipairs(addresses) do
                if not seen[ip] and ip:match("^[%x%.:]+$") and ip:find("[%.:]") and ip ~= "::1" and not ip:match("^127%.") then
                    list[#list + 1] = ip
                    seen[ip] = true
                end
            end
            if #list > 0 then servers[name] = list end
        end
    end
    return servers
end

-- Called by dnsmasq once per list item. Keep the domain local when offline.
local rule = ...
if not rule then return readInterfaceDns end
local domain, name = rule:match("^/([%w%.%-]+)/([%w_%.%-]+)$")
if domain and #domain <= 253 then
    local servers = readInterfaceDns()[name] or {""}
    for _, ip in ipairs(servers) do
        print("/" .. domain .. "/" .. ip)
    end
end

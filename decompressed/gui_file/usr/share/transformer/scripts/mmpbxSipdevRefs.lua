-- Update device references in a single UCI commit. Never treat a failed
-- config read as an empty list of extensions.
local cursor = require("uci").cursor()
local config = "mmpbx"
local wanted, outgoing = {}, {}
local function sip(name)
    return name:match("^sip_dev_%d$")
end

if arg[1] == "sync" then
    for name, section in pairs(assert(cursor:get_all("mmpbxrvsipdev"))) do
        if section[".type"] == "device" and sip(name) then
            wanted[name] = true
        end
    end
else
    assert(arg[1] == "remove")
end

local sections = assert(cursor:get_all(config))
local profile
cursor:foreach(config, "profile", function(s)
    if not profile and s[".name"]:match("^sip_profile_") then
        profile = s[".name"]
    end
end)

for name, section in pairs(sections) do
    local kind = section[".type"]
    if kind == "device" and sip(name) and not wanted[name] then
        assert(cursor:delete(config, name))
    elseif kind == "incoming_map" or kind == "internal_map" or kind == "outgoing_map" then
        local devices = section.device
        if type(devices) ~= "table" then devices = { devices } end
        local keep = {}
        for _, dev in ipairs(devices) do
            if not sip(dev) or wanted[dev] then
                keep[#keep + 1] = dev
                if kind == "outgoing_map" then outgoing[dev] = true end
            end
        end
        if #keep < #devices then
            if #keep == 0 then
                assert(cursor:delete(config, name))
            else
                assert(cursor:set(config, name, "device", keep))
            end
        end
    end
end

for dev in pairs(wanted) do
    if not sections[dev] then assert(cursor:set(config, dev, "device")) end
    if not sections[dev] or sections[dev].config ~= "mmpbxrvsipdev" then
        assert(cursor:set(config, dev, "config", "mmpbxrvsipdev"))
    end
    if not outgoing[dev] and profile then
        local map = "outgoing_map_" .. dev
        assert(not sections[map], "outgoing map name already in use")
        assert(cursor:set(config, map, "outgoing_map"))
        assert(cursor:set(config, map, "device", dev))
        assert(cursor:set(config, map, "profile", { profile }))
        assert(cursor:set(config, map, "priority", { "1" }))
    end
end
assert(cursor:commit(config))

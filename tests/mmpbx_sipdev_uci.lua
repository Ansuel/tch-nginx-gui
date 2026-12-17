-- Feed the apply tests' UCI fixtures to the native cursor interface.
local cursor = {}
function cursor:get_all(config)
    if os.getenv("FAIL_READ") == config then return nil end
    local sections = {}
    local data = os.getenv(config == "mmpbx" and "MMPBX" or "SIPDEV")
    for line in data:gmatch("[^\n]+") do
        local name, option, value = line:match("^%w+%.([%w_]+)%.?([%w_]*)=(.*)$")
        if option == "" then
            sections[name] = { [".name"] = name, [".type"] = value }
        else
            local values = {}
            for v in value:gmatch("'([^']+)'") do values[#values+1] = v end
            sections[name][option] = #values == 1 and values[1] or values
        end
    end
    return sections
end
function cursor:foreach(config, kind, callback)
    for _, s in pairs(self:get_all(config)) do
        if s[".type"] == kind then callback(s) end
    end
end
function cursor:set(config, name, key, value)
    local target = config .. "." .. name
    if not value then
        print("uci:set " .. target .. "=" .. key)
    elseif type(value) == "table" then
        print("uci:list " .. target .. "." .. key .. "=" .. table.concat(value, " "))
    else
        print("uci:set " .. target .. "." .. key .. "=" .. value)
    end
    return true
end
function cursor:delete(config, name)
    print("uci:-q delete " .. config .. "." .. name)
    return true
end
function cursor:commit(config)
    print("uci:commit " .. config)
    if os.getenv("SIMULATE_EDIT") and arg[1] == "sync" then
        local path = os.getenv("PBX_FILE")
        local f = assert(io.open(path))
        local initial = f:read("*a")
        f:close()
        print("before:" .. initial)
        local output = assert(io.open(path, "w"))
        output:write("updated")
        output:close()
    end
    return true
end
package.loaded.uci = { cursor = function() return cursor end }

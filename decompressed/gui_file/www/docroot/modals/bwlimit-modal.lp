--pretranslated: do not change this file
 
-- Localization
gettext.textdomain('webui-core')

local proxy = require("datamodel")
local ui_helper = require("web.ui_helper")
local post_helper = require("web.post_helper")
local content_helper = require("web.content_helper")
local message_helper = require("web.uimessage_helper")

local match, gsub, lower, format = string.match, string.gsub, string.lower, string.format
local sort, concat = table.sort, table.concat
local tonumber, tostring, ipairs, type = tonumber, tostring, ipairs, type

local DEVICE_PATH = "uci.bwlimit.device."
local MAX_MBIT = 10000

-- BEGIN bwlimit logic

-- Datamodel and POST values are tainted objects in the web framework:
-- tostring() does not give their text, they have to be untainted first
local function plain(value)
    if value and string.untaint then value = string.untaint(value) end
    return tostring(value or "")
end

local function esc(value)
    value = plain(value)
    return (gsub(value, "[&<>\"']", {
        ["&"] = "&amp;", ["<"] = "&lt;", [">"] = "&gt;", ['"'] = "&quot;", ["'"] = "&#39;",
    }))
end

local function trim(value)
    return (gsub(plain(value), "^%s*(.-)%s*$", "%1"))
end

-- "12:ab:..." or "12AB..." -> twelve lowercase hex digits, nil when it is not a MAC
local function macId(mac)
    local id = lower((gsub(plain(mac), "[:%-]", "")))
    if match(id, "^%x%x%x%x%x%x%x%x%x%x%x%x$") then return id end
    return nil
end

local function idToMac(id)
    return (gsub(id, "(%x%x)", "%1:"):sub(1, 17))
end

-- Limit in Mbit/s: empty or 0 means "no limit". Returns the cleaned text, or nil + error.
local function parseLimit(text)
    text = trim(text)
    if text == "" then return "" end
    if not match(text, "^%d+%.?%d*$") then return nil end
    local number = tonumber(text)
    if not number or number > MAX_MBIT then return nil end
    if number == 0 then return "" end
    -- below 8 kbit/s tc cannot do anything useful
    if number < 0.008 then return nil end
    return format("%g", number)
end

-- Currently connected hosts + hosts that already have a limit, one row per MAC
local function buildRows()
    local rows, order = {}, {}

    local hosts = content_helper.getMatchedContent("rpc.hosts.host.") or {}
    for _, host in ipairs(hosts) do
        local id = macId(host.MACAddress)
        if id and not rows[id] then
            local name = trim(host.FriendlyName)
            if name == "" then name = trim(host.HostName) end
            rows[id] = {
                id = id, mac = idToMac(id), name = name, ip = trim(host.IPAddress),
                online = host.State == "1", down = "", up = "",
            }
            order[#order + 1] = id
        end
    end

    local saved = content_helper.getMatchedContent(DEVICE_PATH .. "@.") or {}
    for _, entry in ipairs(saved) do
        local id = macId(entry.mac)
        if id then
            if not rows[id] then
                rows[id] = {
                    id = id, mac = idToMac(id), name = trim(entry.name), ip = "",
                    online = false, down = "", up = "",
                }
                order[#order + 1] = id
            end
            rows[id].down = trim(entry.down)
            rows[id].up = trim(entry.up)
            -- getMatchedContent gives the section as a path: uci.bwlimit.device.@<name>.
            rows[id].section = match(plain(entry.__path or entry.path), "@([^%.]+)%.$")
            rows[id].saved = true
        end
    end

    sort(order, function(a, b)
        local x, y = rows[a], rows[b]
        if x.online ~= y.online then return x.online end
        local nx, ny = lower(x.name ~= "" and x.name or x.mac), lower(y.name ~= "" and y.name or y.mac)
        if nx ~= ny then return nx < ny end
        return a < b
    end)
    return rows, order
end

-- Validate and store the limits posted from the table.
-- Returns changed (boolean) and a list of error messages; nothing is written when there are errors.
local function saveDevices(args, rows)
    local errors, plan = {}, {}

    for key in pairs(args) do
        local id = match(key, "^down_(%x%x%x%x%x%x%x%x%x%x%x%x)$")
        if id then
            id = lower(id)
            local row = rows[id]
            local mac = row and row.mac or idToMac(id)
            local label = row and row.name ~= "" and row.name or mac
            local down = parseLimit(args["down_" .. id] or args["down_" .. id:upper()])
            local up = parseLimit(args["up_" .. id] or args["up_" .. id:upper()])
            if not down or not up then
                errors[#errors + 1] = format("%s: %s", esc(label), T"enter a number of Mbit/s between 0.01 and 10000, or leave it empty for no limit")
            else
                plan[#plan + 1] = { id = id, mac = mac, name = row and row.name or "", down = down, up = up, row = row }
            end
        end
    end
    if #errors > 0 then return false, errors end

    local changed = false
    local function check(mac, ok, err)
        if ok then
            changed = true
        else
            if type(err) == "table" then err = err[1] and err[1].errmsg end
            errors[#errors + 1] = format("%s: %s", mac, tostring(err or T"cannot save the limit"))
        end
    end
    for _, item in ipairs(plan) do
        local row = item.row
        local section = row and row.section or ("m_" .. item.id)
        local path = DEVICE_PATH .. "@" .. section .. "."
        local exists = row and row.saved
        if item.down == "" and item.up == "" then
            if exists then
                check(item.mac, proxy.del(path))
            end
        else
            local current = exists and row or { down = "", up = "", name = "" }
            if not exists then
                local ok, err = proxy.add(DEVICE_PATH, section)
                if not ok then
                    errors[#errors + 1] = format("%s: %s", item.mac, tostring(err or T"cannot save the limit"))
                end
                if ok then
                    changed = true
                    check(item.mac, proxy.set(path .. "mac", item.mac))
                    check(item.mac, proxy.set(path .. "enabled", "1"))
                end
            end
            if #errors == 0 then
                if not exists or current.down ~= item.down then check(item.mac, proxy.set(path .. "down", item.down)) end
                if not exists or current.up ~= item.up then check(item.mac, proxy.set(path .. "up", item.up)) end
                if item.name ~= "" and (not exists or current.name ~= item.name) then check(item.mac, proxy.set(path .. "name", item.name)) end
            end
        end
    end
    return changed, errors
end

-- The engine writes its messages in English: show the known ones translated
local function statusMessage(message)
    local fixed = {
        ["limiter disabled"] = T"limiter disabled",
        ["no device has a limit"] = T"no device has a limit",
        ["stopped"] = T"stopped",
    }
    message = plain(message)
    if fixed[message] then return fixed[message] end
    local dev = match(message, "^limits applied on (.+)$")
    if dev then return format(T"limits applied on %s", dev) end
    return message
end

-- END bwlimit logic

local function readStatus()
    local status = { state = "", message = "", rules = "0" }
    local file = io.open("/tmp/bwlimit.status", "r")
    if file then
        for line in file:lines() do
            local key, value = match(line, "^(%w+)=(.*)$")
            if key then status[key] = value end
        end
        file:close()
    end
    return status
end

local available = io.open("/etc/init.d/bwlimit", "r") and proxy.get("uci.bwlimit.config.")

if not available then
    ngx.print(ui_helper.createHeader(T"Bandwidth Limiter", false, false))
    ngx.print('<div class="modal-body update">')
    ngx.print(ui_helper.createMessages({ { content = T"The bandwidth limiter is not installed on this gateway.", level = "error" } }))
    ngx.print('</div>')
    ngx.print(ui_helper.createFooter())
    return
end

local mapParams = {
    enabled = "uci.bwlimit.config.enabled",
    disable_fastcache = "uci.bwlimit.config.disable_fastcache",
}

local mapValid = {
    enabled = post_helper.validateBoolean,
    disable_fastcache = post_helper.validateBoolean,
}

local rows = buildRows()
local deviceErrors = {}
local devicesChanged = false
local saved = false

if ngx.var.request_method == "POST" then
    local args = ngx.req.get_post_args()
    if args.action == "SAVE" then
        devicesChanged, deviceErrors = saveDevices(args, rows)
        for _, err in ipairs(deviceErrors) do
            message_helper.pushMessage(err, "error")
        end
        saved = #deviceErrors == 0
    end
end

local data, helpmsg = post_helper.handleQuery(mapParams, mapValid)

if devicesChanged then
    proxy.apply()
end

if data["disable_fastcache"] == nil or data["disable_fastcache"] == "" then
    data["disable_fastcache"] = "1"
end

-- Show the stored values (not the rejected input) after a save
local order
rows, order = buildRows()
local status = readStatus()

local statusText = statusMessage(status.message)
if status.state == "active" then
    statusText = format("%s (%s %s)", statusText, status.rules, T"device(s) limited")
end
if statusText == "" then statusText = T"not applied yet" end

-- Light like on the home card: grey off, green active, red error, orange being applied
local statusLight = "2"
if plain(data["enabled"]) ~= "1" then
    statusLight = "0"
elseif saved then
    statusLight = "2"
    statusText = T"Applying changes..."
elseif status.state == "error" then
    statusLight = "4"
elseif status.state == "active" then
    statusLight = "1"
end

local statusFinal = statusLight ~= "2" or #order == 0

ngx.print('\n\n')
ngx.print(ui_helper.createHeader(T"Bandwidth Limiter", false, false))
ngx.print('\n<div class="modal-body update">\n')
local lp = require("web.lp")
lp.setpath("/www/snippets/")
lp.include("tabs-wanservices.lp")
ngx.print('\n  <form class="form-horizontal" method="post" action="/modals/bwlimit-modal.lp">\n    ')
ngx.print(ui_helper.createMessages(message_helper.popMessages()))
ngx.print('\n      <fieldset>\n        ')
ngx.print(ui_helper.createSwitch(T"Enabled", "enabled", data["enabled"], nil, helpmsg["enabled"]),
          ui_helper.createSwitch(T"Turn Fast Cache off while limits are active", "disable_fastcache", data["disable_fastcache"], nil, helpmsg["disable_fastcache"]),
          '<div class="control-group"><label class="control-label">', esc(T"Status"), '</label>',
          '<div class="controls" id="bwlimit-status" data-final="', statusFinal and "1" or "0", '">', ui_helper.createSimpleLight(statusLight, esc(statusText)), '</div></div>')
ngx.print('<div class="bwlimit-notes" style="margin: 5px 0 20px 0; padding: 0 20px 0 12px; max-width: 900px; box-sizing: border-box;">',
          '<p style="margin: 0 0 8px 0;">', esc(T"Fast Cache speeds up routing but lets traffic skip the limiter: leave this on for the limits to work. It is turned back on when no limit is active."), '</p>',
          '<p style="margin: 0;">', esc(T"Speeds are in Mbit/s (for example 20 or 0.5). Leave a field empty for no limit. Download is internet to the device, upload is device to internet."), '</p>',
          '</div>\n')

ngx.print('      <table class="table table-striped" id="bwlimit-table">\n        <thead><tr>')
ngx.print('<th>', esc(T"Device"), '</th><th>', esc(T"IP address"), '</th><th>', esc(T"MAC address"),
          '</th><th>', esc(T"Download (Mbit/s)"), '</th><th>', esc(T"Upload (Mbit/s)"), '</th>')
ngx.print('</tr></thead>\n        <tbody>\n')
if #order == 0 then
    ngx.print('<tr><td colspan="5">', esc(T"No device found."), '</td></tr>\n')
end
for _, id in ipairs(order) do
    local row = rows[id]
    local name = row.name ~= "" and row.name or T"Unknown"
    if not row.online then name = name .. " (" .. T"offline" .. ")" end
    ngx.print('<tr><td>', esc(name), '</td><td>', esc(row.ip), '</td><td>', esc(row.mac), '</td>',
              '<td><input type="text" class="span1" maxlength="8" name="down_', id, '" value="', esc(row.down), '"></td>',
              '<td><input type="text" class="span1" maxlength="8" name="up_', id, '" value="', esc(row.up), '"></td></tr>\n')
end
ngx.print('        </tbody>\n      </table>\n  </form>\n</div>\n')
ngx.print([===[
<script>
$("#bwlimit-table input").on("input", function () {
    $("#modal-no-change").hide();
    $("#modal-changes").removeClass("hide").show();
});
// The engine applies the changes after the page is built: ask again for a few seconds
// and update the status text, so there is no need to close and reopen the modal
(function () {
    var tries = 0, started = Date.now(), finished = false;
    function poll() {
        var node = $("#bwlimit-status");
        if (finished || !node.length || ++tries > 40) return;
        if (node.attr("data-final") === "1") return;
        $.ajax({url: "/modals/bwlimit-modal.lp", type: "GET", dataType: "html", cache: false})
            .done(function (html) {
                var fresh = $("<div>").append($.parseHTML(html, document, false)).find("#bwlimit-status");
                var current = $("#bwlimit-status");
                if (!current.length || !fresh.length || Date.now() - started < 3000) return;
                current.html(fresh.html());
                if (fresh.attr("data-final") === "1") finished = true;
            })
            .always(function () { window.setTimeout(poll, 1000); });
    }
    window.setTimeout(poll, 1000);
}());
</script>
]===])
ngx.print(ui_helper.createFooter())
ngx.print('\n')
--pretranslated: do not change this file
 
-- Enable localization
gettext.textdomain('webui-printersharing')

local proxy = require("datamodel")
local ui_helper = require("web.ui_helper")
local lp = require("web.lp")
local post_helper = require("web.post_helper")
local content_helper = require("web.content_helper")
local attributes = { span = { class = "span4" } }
local message_helper = require("web.uimessage_helper")
local format = string.format

if not ngx.ctx.session:hasAccess("/modals/printersharing-modal.lp") then
  return ngx.exit(ngx.HTTP_NOT_FOUND)
end

local printer_enabled = "uci.printersharing.config.enabled"
local enabled = proxy.get(printer_enabled)
if not (enabled and enabled[1] and enabled[1].value ~= nil) then
  return ngx.exit(ngx.HTTP_NOT_FOUND)
end

local mapParams = { printersharing_enabled = printer_enabled }
local printer_webui = "uci.printersharing.config.webui"
local webui = proxy.get(printer_webui)
if webui and webui[1] then
  mapParams.printersharing_webui = printer_webui
end

local mapValid = {
  printersharing_enabled = post_helper.validateBoolean,
  printersharing_webui = post_helper.validateBoolean,
}

local content, helpmsg = post_helper.handleQuery(mapParams, mapValid)

local content_samba = {
  hostname        = "uci.system.system.@system[0].hostname",
  localdevIP      = "uci.network.interface.@lan.ipaddr",
}
if content_helper.fileExists("/etc/init.d/samba") then
  content_samba.samba_enabled = "uci.samba.samba.enabled"
end

content_helper.getExactContent(content_samba)
-- usb Devices
local usbdev_columms = {
  {
     header = T"Port",
     type = "text",
     readonly = true,
  },
  {
     header = T"Printer Name",
     type = "text",
     readonly = true,
  },
  {
     header = T"Manufacturer",
     type = "text",
     readonly = true,
  },
  {
     header = T"Version",
     type = "text",
     readonly = true,
  },
}

local usbdev_options = {
    tableid = "usbDev",
    basepath = "sys.usb.device.",
    canAdd = false,
    canEdit = false,
    canDelete = false,
}

local usbpart_data = {}
local function createUsbPartitionTable()
    local usbdev_data = proxy.get("sys.usb.")
    if not usbdev_data then
        return
    end

    local path_list = {}
    for _, v in ipairs(usbdev_data) do
      if v.param == "bInterfaceClass" and v.value == "07" then
         path_list[#path_list+1] = string.match(v.path, "(sys.usb.device.%d+.)interface.%d+.$")
      end
    end

    for i=1, #path_list do
      usbpart_data[i]={}
      for j=1,#usbdev_columms,1 do
        usbpart_data[i][j] = " "
      end
      local params_t =
      {
        [ "path" .. path_list[i] ]  = 1,
        [ "product" .. path_list[i] ] = 2,
        [ "manufacturer" .. path_list[i] ] = 3,
        [ "version" .. path_list[i] ] = 4,
      }
      for _, v in ipairs(usbdev_data) do
        if v.param and v.path and params_t[v.param .. v.path] then
          usbpart_data[i][params_t[v.param .. v.path]] = v.value
        end
      end --endof for usbdev_data
    end   --endof for #path_list
end

createUsbPartitionTable()

local function concatPrinter(printer_table, delimiter)
    local result = ""
    for _, v in ipairs(printer_table) do
      result = result .. delimiter .. v
    end
    return result
end

local function removeDuplicateEntry(usbpart_data)
    local tableDict, duplicateIndices = {}, {}
    -- Converts all nested tables into string and also to find all duplicate indices
    for i, t in ipairs(usbpart_data) do
      local key = concatPrinter(t, "|")
      if not tableDict[key] then
        tableDict[key] = true
      else
         duplicateIndices[#duplicateIndices+1] = i
      end
    end
    -- Iteration over duplicate indices from backwards and removed the value
    for i = #duplicateIndices, 1, -1 do
      table.remove(usbpart_data, duplicateIndices[i])
    end
    return usbpart_data
end

local info_box = {
    alert = {
        class = "alert alert-info",
    }
}

removeDuplicateEntry(usbpart_data)

gettext.textdomain("webui-core")
ngx.print(ui_helper.createHeader(T"Sharing", false, true))
ngx.print('<div class="modal-body update">')
lp.setpath("/www/snippets/")
lp.include("tabs-sharing.lp")
gettext.textdomain("webui-printersharing")
ngx.print('\
  <form class="form-horizontal" method="post" action="modals/printersharing-modal.lp">\
    ');  ngx.print(ui_helper.createMessages(message_helper.popMessages())); ngx.print('\
    ');  
      local html = {}
      html[#html+1] = ui_helper.createSwitch(T"Enabled", "printersharing_enabled", content["printersharing_enabled"], attributes)
      if mapParams.printersharing_webui then
        html[#html+1] = ui_helper.createSwitch(T"Web Interface", "printersharing_webui", content["printersharing_webui"], attributes)
        html[#html+1] = ui_helper.createAlertBlock(format(T"CUPS Web Interface at <a href=\"http://%s:631\">http://%s:631</a> or <a href=\"http://%s:631\">http://%s:631</a>",content_samba.localdevIP,content_samba.localdevIP,content_samba.hostname,content_samba.hostname), info_box)
      end
      html[#html+1] = "<fieldset><legend>" .. T"Printer Information" .. "</legend>"
      if content.printersharing_enabled == '1' then
        if content_samba.samba_enabled == '1' then
          html[#html+1] = format("<div class=\"simple-desc span4\">"..T"To connect: \\\\%s\\ or \\\\%s\\ ".."</div>",content_samba.localdevIP,content_samba.hostname)
        else
          html[#html+1] = format("<div class=\"simple-desc span4\">"..T"SMB/CIFS is disabled".."</div>")
        end
      end
      html[#html+1] = ui_helper.createTable(usbdev_columms, usbpart_data, usbdev_options, nil, usbdev_helpmsg)
      html[#html+1] = "</fieldset>"
      ngx.print(html)
      ngx.print('\
  </form>\
</div>\
');  ngx.print(ui_helper.createFooter())   ngx.print('\
'); 

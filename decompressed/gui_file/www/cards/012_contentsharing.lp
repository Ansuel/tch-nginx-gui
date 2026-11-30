--pretranslated: do not change this file
 
-- Enable localization
gettext.textdomain('webui-contentsharing')

local tinsert = table.insert
local proxy = require("datamodel")
local ui_helper = require("web.ui_helper")
local attributes = { light = {}, span = {} }
local content_helper = require("web.content_helper")
local sub, match = string.sub, string.match
local session = ngx.ctx.session
local modalPath = nil
local printer_state
if session:hasAccess("/modals/printersharing-modal.lp") then
  local result = proxy.get("uci.printersharing.config.enabled")
  if result and result[1] then
    printer_state = result[1].value
  end
end
if session:hasAccess("/modals/contentsharing-modal.lp") then
  modalPath = "/modals/contentsharing-modal.lp"
elseif printer_state ~= nil then
  modalPath = "/modals/printersharing-modal.lp"
end
local content = {}



local samba_available = content_helper.fileExists("/etc/init.d/samba")
if samba_available then
	local sambaMapParams = {
		samba_filesharing	= "uci.samba.samba.filesharing",
		samba_name			= "uci.samba.samba.name",
	}
    for k,v in pairs(sambaMapParams) do
        content[k] = v
    end
end

local dlna_available = content_helper.fileExists("/etc/init.d/dlnad")
if dlna_available then
	local dlnaMapParams = {
		dlna_enabled	= "uci.dlnad.config.enabled",
		dlna_name		= "uci.dlnad.config.friendly_name",
	}
    for k,v in pairs(dlnaMapParams) do
        content[k] = v
    end
end
if samba_available or dlna_available then
	content_helper.getExactContent(content)
end

local sambastate, dlnastate

if samba_available then
	if content["samba_filesharing"] ~= "0" then
		sambastate = T"SMB/CIFS Filesharing enabled"
	else
		sambastate = T"SMB/CIFS Filesharing disabled"
	end
end
if dlna_available then
	if content["dlna_enabled"] == "1" then
		dlnastate = T"DLNA enabled"
	else
		dlnastate = T"DLNA disabled"
	end
end

local usb_sys_path = "sys.usb.device."
local usb_sys_content = content_helper.getMatchedContent(usb_sys_path)

local usbtab = {}
for i, v in ipairs(usb_sys_content) do
        local basepath = match(v["__path"], "sys%.usb%.device%.([^%.]+)")
  local usb_partition = content_helper.getMatchedContent("sys.usb.device."..basepath..".partition.")
        local check = 0
        for _,y in ipairs(usb_partition) do
                if y["FileSystem"] then
                        check = 1
                end
        end
        if check == 1 then
                local port = sub(v["path"],#v["path"])
                usbtab["usb"..port] = {value=T"USB Port"..port..": "..v["product"], usbcon = "green"}
        end
end
  ngx.print('\
\
\
<div class="span3">\
	<div class="smallcard" data-aos="zoom-in" data-aos-anchor-placement="center-bottom" data-aos-easing="ease-in-back">\
		');  gettext.textdomain("webui-core"); ngx.print(ui_helper.createCardHeader(T"Sharing", modalPath) ); ngx.print('\
		<div class="content card_bg" data-bg-text="&#xf07c;">\
		<div class="divtable">\
			');  
				local html = {}
				if samba_available then
					attributes.light.id = "Samba_Filesharing_Enabled_Led"
					attributes.span.id = "Samba_Filesharing_Enabled"
					tinsert(html, ui_helper.createSimpleLight(content["samba_filesharing"], sambastate, attributes,"fas fa-hdd"))
				end
				if dlna_available then
					attributes.light.id = "Dlna_Enabled_Led"
					attributes.span.id = "Dlna_Enabled"
					tinsert(html, ui_helper.createSimpleLight(content["dlna_enabled"], dlnastate, attributes,"fa fa-folder"))
				end
  if printer_state ~= nil then
    gettext.textdomain("webui-printersharing")
    local status = printer_state == "1" and T"Printer sharing enabled" or T"Printer sharing disabled"
    tinsert(html, ui_helper.createSimpleLight(printer_state, status, nil, "fa-print"))
    local seen = {}
    for _, entry in ipairs(proxy.get(usb_sys_path) or {}) do
      if entry.param == "bInterfaceClass" and entry.value == "07" then
        local index = match(entry.path, "^sys%.usb%.device%.(%d+)%.interface%.%d+%.$")
        if index and not seen[index] then
          seen[index] = true
          local path = usb_sys_path .. index .. "."
          local printer = { product = path .. "product", manufacturer = path .. "manufacturer" }
          content_helper.getExactContent(printer)
          tinsert(html, ui_helper.createSimpleLight("1", printer.product .. " - " .. printer.manufacturer))
        end
      end
    end
  end

  for i,v in pairs(usbtab) do
                                        tinsert(html, ui_helper.createSimpleLight(nil, v.value, { light = { class = v.usbcon } }))
                                end
				ngx.print(html)
			  ngx.print('\
			  </div>\
		</div>\
	</div>\
</div>\
\
'); 

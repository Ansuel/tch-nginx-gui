import re
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / "decompressed/gui_file"
MAP = GUI / "usr/share/transformer/mappings/uci/mmpbxrvsipdev.map"
MODAL = GUI / "www/docroot/modals/mmpbx-sipdevice-modal.lp"
INOUT_MODAL = GUI / "www/docroot/modals/mmpbx-inoutgoingmap-modal.lp"
INTERNAL_MODAL = GUI / "www/docroot/modals/mmpbx-internalcalls-modal.lp"
TABS = GUI / "www/snippets/tabs-voice.lp"

SERVER_OPTIONS = (
    "user_friendly_name", "interface", "registrar_port", "tcp_support",
    "registrar_auth", "domain", "x_reason_answered", "media_timeout",
    "realtime_qos_field", "realtime_qos_value", "sip_qos_field",
    "sip_qos_value", "tcp_keepalive_time", "tcp_keepalive_intvl",
    "tcp_keepalive_probes", "push_notification_support",
)
GLOBAL_OPTIONS = ("trace_level", "radvision_trace_level")


INTERNAL_HARNESS = r"""
-- Tainted values are userdata in ngx: modelled as tables that fail as plain
-- table keys, in table.concat and in string methods. string.untaint unwraps them.
local TAINT = {}
local function tainted(s) return setmetatable({ s = s }, TAINT) end
function string.istainted(v) return getmetatable(v) == TAINT end
function string.untaint(v) return v.s end

POSTED = POSTED_FN(tainted)
local calls = {}
local fxs = { "fxs_dev_0", "fxs_dev_1" }
local data = {}
local function entry(path, param, value) return { path = path, param = param, value = tainted(value) } end
for i, name in ipairs(fxs) do
  data["uci.mmpbxbrcmfxsdev.device."] = data["uci.mmpbxbrcmfxsdev.device."] or {}
  table.insert(data["uci.mmpbxbrcmfxsdev.device."],
    entry("uci.mmpbxbrcmfxsdev.device.@" .. name .. ".user_friendly_name", "user_friendly_name", "Phone " .. i))
end
local profiles = { internal_profile_0 = { "100", { "fxs_dev_0", "fxs_dev_1" }, "fxs_dev_0" },
                   internal_profile_1 = { "101", { "fxs_dev_0" }, "fxs_dev_1" } }
local order = { "internal_profile_0", "internal_profile_1" }
local pn = {}
for _, name in ipairs(order) do
  local number, ring, from = profiles[name][1], profiles[name][2], profiles[name][3]
  pn[#pn + 1] = { path = "uci.mmpbxinternalnet.profile.@" .. name .. "." }
  data["uci.mmpbxinternalnet.profile.@" .. name .. ".number"] = { entry("p", "number", number) }
  data["uci.mmpbxinternalnet.profile.@" .. name .. ".enabled"] = { entry("p", "enabled", "1") }
  data["uci.mmpbx.internal_map.@internal_map_" .. name .. ".device"] = { entry("p", "device", from) }
  local list = {}
  for _, dev in ipairs(ring) do list[#list + 1] = entry("p", "value", dev) end
  data["uci.mmpbx.incoming_map.@incoming_map_" .. name .. ".device."] = list
end

package.loaded["datamodel"] = {
  get = function(path) return data[path] end,
  getPN = function() return pn end,
  set = function(...) calls[#calls + 1] = "set" end,
  add = function(...) calls[#calls + 1] = "add" end,
  del = function(...) calls[#calls + 1] = "del" end,
  apply = function() calls[#calls + 1] = "apply" end,
}
local out = {}
package.loaded["web.ui_helper"] = {
  createHeader = function() return "" end, createFooter = function() return "" end,
  createMessages = function() return "" end, createAlertBlock = function(m) return "ALERT:" .. m end,
}
package.loaded["web.uimessage_helper"] = { popMessages = function() return {} end }
package.loaded["web.web"] = { html_escape = function(s) if string.istainted(s) then s = s.s end return (tostring(s):gsub("&", "&amp;")) end }
package.loaded["web.lp"] = { setpath = function() end, include = function() end }
gettext = { textdomain = function() end }
function T(s) return s end
ngx = {
  var = { request_method = POSTED and "POST" or "GET", uri = "/modals/x.lp", args = "" },
  req = { get_post_args = function() return POSTED end },
  print = function(s) out[#out + 1] = s end,
}
assert(loadfile(PAGE))()
print(table.concat(out))
print("CALLS:" .. table.concat(calls, ","))
"""


class MmpbxSipdevGuiTests(unittest.TestCase):
    def test_map_exposes_all_plugin_options(self):
        source = MAP.read_text()
        for option in SERVER_OPTIONS + GLOBAL_OPTIONS:
            self.assertIn(f'"{option}"', source)
        self.assertIn('section = "sip_server"', source)
        self.assertIn('section = "global"', source)
        self.assertIn('type = "mmpbxrvsipdev"', source)

    def test_switch_and_server_form(self):
        source = MODAL.read_text()
        self.assertIn("uci.modgui.var.mmpbx_sipdev", source)
        for option in SERVER_OPTIONS + GLOBAL_OPTIONS:
            if option == "push_notification_support":
                # Telstra push stays out of the form
                self.assertNotIn(option, source)
                continue
            self.assertIn(f"uci.mmpbxrvsipdev.sip_server.{option}"
                          if option in SERVER_OPTIONS
                          else f"uci.mmpbxrvsipdev.global.{option}", source)
        for hidden in ("push_type", "push_token", "defaultpassword"):
            self.assertNotIn(hidden, source)
        # server form and device table only render while the switch is on
        self.assertIn('if sipdev_enabled then', source)

    def test_switch_change_writes_no_mmpbxrvsipdev_path(self):
        source = MODAL.read_text()
        # the switch has its own map and handler; the footer Save posts the whole modal
        switch_map = source.split("local switch_params = {", 1)[1].split("}", 1)[0]
        self.assertIn("uci.modgui.var.mmpbx_sipdev", switch_map)
        self.assertNotIn("mmpbxrvsipdev", switch_map)
        self.assertIn('(posted.mmpbx_sipdev == "1") ~= (switch_content.mmpbx_sipdev == "1")', source)
        # when the switch changed, the server and table handlers do not run
        self.assertIn("if switch_changed then\n    server_content = load_content(server_params)", source)
        self.assertIn("if sipdev_enabled and not switch_changed then\n  sipdev_data, sipdev_helpmsg = post_helper.handleTableQuery", source)
        # the server handler runs only in the else branch
        server = source.split("if switch_changed then\n    server_content", 1)[1]
        self.assertIn("else\n    server_content, server_helpmsg = post_helper.handleQuery(server_params, server_valid)", server)

    def test_device_table_is_editable_and_named(self):
        source = MODAL.read_text()
        for flag in ("canAdd = true", "canEdit = true", "canDelete = true",
                     "addNamedObject = true", "maxEntries = max_devices", "max_devices = 10"):
            self.assertIn(flag, source)
        self.assertIn('sipdev_path = "uci.mmpbxrvsipdev.device."', source)
        self.assertIn('sipdev_table_path = sipdev_path .. "@."', source)
        self.assertIn("basepath = sipdev_table_path", source)
        self.assertIn("loadTableData(sipdev_table_path", source)
        self.assertIn('"sip_dev_" .. i', source)
        self.assertIn("for i = 0, max_devices - 1 do", source)

    def test_password_never_rendered_and_empty_keeps_value(self):
        source = MODAL.read_text()
        self.assertIn('type = "password"', source)
        self.assertIn('row[password_column] = ""', source)
        self.assertIn('object[key] = nil', source)

    def test_table_columns_do_not_collide_with_form_fields(self):
        source = MODAL.read_text()
        table = source.split("local sipdev_columns = {", 1)[1].split("local password_column", 1)[0]
        column_names = re.findall(r'^    name = "(\w+)"', table, re.M)
        self.assertTrue(column_names)
        form_fields = set(SERVER_OPTIONS + GLOBAL_OPTIONS + ("mmpbx_sipdev",))
        self.assertEqual(form_fields & set(column_names), set())
        self.assertIn("ext_name = post_helper.getValidateStringLengthInRange(1, 63)", source)  # the plugin rejects a device without a name

    def test_password_dummy_is_not_stored(self):
        source = MODAL.read_text()
        self.assertIn('value == "" or value == "********"', source)
        self.assertIn('sipdev_columns[password_column].default = ""', source)

    def test_status_columns(self):
        source = MODAL.read_text()
        self.assertIn("rpc.mmpbx.rvsipdev.", source)
        for name in ("registered", "clientAddress"):
            self.assertIn(name, source)
        self.assertIn(".profileUsable", source)

    def test_unsupported_notice(self):
        source = MODAL.read_text()
        for fact in ("/proc/sys/kernel/osrelease", "4.1.52", "/usr/lib/librv_b2b.so",
                     "/usr/lib/librv_sips.so", "/usr/lib/librv_sip.so",
                     "/rom/usr/lib/mmpbx/libmmpbxrvsipdev.so"):
            self.assertIn(fact, source)
        self.assertIn("alert-error", source)

    def test_inout_map_lists_sip_devices(self):
        source = INOUT_MODAL.read_text()
        self.assertIn('"mmpbxrvsipdev"', source)
        # the device sort needs an order for the "sip_dev_N" prefix
        self.assertIn("s = 3,", source)

    def test_internal_calls_tab_and_paths(self):
        self.assertIn('{"mmpbx-internalcalls-modal.lp", T"Internal Calls"}', TABS.read_text())
        source = INTERNAL_MODAL.read_text()
        for path in ('"uci.mmpbxinternalnet.profile."', '"uci.mmpbx.internal_map.@internal_map_"',
                     '"uci.mmpbx.incoming_map.@incoming_map_"', '"uci.mmpbx.profile."',
                     'internal_network = "internal_net"'):
            self.assertIn(path, source)
        # delete removes the four sections of the profile
        for section in ('remove("mmpbxinternalnet", "profile", name)', 'remove("mmpbx", "profile", name)',
                        'remove("mmpbx", "internal_map", "internal_map_" .. name)',
                        'remove("mmpbx", "incoming_map", "incoming_map_" .. name)'):
            self.assertIn(section, source)
        self.assertIn('"internal_profile_" .. free_n', source)
        # transformer addresses named sections as uci.<config>.<type>.@<section>.
        self.assertNotRegex(source, r'uci\.mmpbx\.(incoming|internal)_map_')
        self.assertEqual(source.count("proxy.apply()"), 1)
        for forbidden in ("Home Assistant", "HA "):
            self.assertNotIn(forbidden, source)

    def test_internal_calls_web_rule_registered(self):
        unlock = (GUI / "tmp/web_unlock").read_text()
        self.assertIn("\tlist rules 'mmpbxinternalcallsmodal'\n", unlock)
        self.assertIn("config rule 'mmpbxinternalcallsmodal'\n\toption target "
                      "'/modals/mmpbx-internalcalls-modal.lp'\n\tlist roles 'admin'\n"
                      "\tlist roles 'engineer'\n", unlock)
        script = (GUI / "etc/modgui_scripts/04_config.sh").read_text()
        for line in ("uci set web.mmpbxinternalcallsmodal=rule",
                     "uci set web.mmpbxinternalcallsmodal.target=/modals/mmpbx-internalcalls-modal.lp",
                     "uci add_list web.mmpbxinternalcallsmodal.roles=admin",
                     "uci add_list web.mmpbxinternalcallsmodal.roles=engineer",
                     "uci add_list web.ruleset_main.rules=mmpbxinternalcallsmodal"):
            self.assertIn(line, script)
        # the block runs before the existing web commit
        self.assertLess(script.index("web.mmpbxinternalcallsmodal=rule"), script.index("uci commit web"))

    def test_internal_number_validation(self):
        source = INTERNAL_MODAL.read_text()
        self.assertIn('"^[%d%*#]+$"', source)
        self.assertIn("#value <= 32", source)
        self.assertIn("used[row.number]", source)
        self.assertIn("Number must be unique", source)

    def test_device_names_are_untainted_before_use_as_keys(self):
        source = MODAL.read_text()
        self.assertIn("string.untaint(entry.path)", source)

    def test_internal_calls_reveals_save_button_for_table_inputs(self):
        source = INTERNAL_MODAL.read_text()
        self.assertIn('$("#internalcalls input, #internalcalls select").on("change"', source)
        self.assertIn(r'''$(\'#internalcalls input[type="text"]\').on("input"''', source)
        self.assertEqual(source.count('$("#modal-changes").delay(350).fadeIn(300);'), 2)

    def test_internal_calls_table_has_no_checkbox_class(self):
        # main JS delegates "table .checkbox" change to a TABLE-MODIFY post that reverts the click
        self.assertNotIn('class="checkbox', INTERNAL_MODAL.read_text())
        html = self.run_internal_page("return nil")
        self.assertNotIn("checkbox inline", html)
        self.assertNotIn('class="checkbox', html)

    def run_internal_page(self, posted_lua):
        # posted_lua: Lua body of a function(tainted) returning the post args, or "nil" for a GET
        script = f"PAGE = {str(INTERNAL_MODAL)!r}\nPOSTED_FN = function(tainted) {posted_lua} end\n" + INTERNAL_HARNESS
        result = subprocess.run(["lua", "-"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_render_checks_tainted_ring_devices(self):
        html = self.run_internal_page("return nil")
        for name in ("ring_0_fxs_dev_0", "ring_0_fxs_dev_1", "ring_1_fxs_dev_0"):
            self.assertIn(f'name="{name}" value="1" checked', html)
        self.assertNotIn('name="ring_1_fxs_dev_1" value="1" checked', html)

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_unchanged_save_writes_nothing(self):
        out = self.run_internal_page("""
            local t = tainted
            return { action = "SAVE", new_number = t(""),
              number_0 = t("100"), enabled_0 = t("1"), from_0 = t("fxs_dev_0"),
              ring_0_fxs_dev_0 = t("1"), ring_0_fxs_dev_1 = t("1"),
              number_1 = t("101"), enabled_1 = t("1"), from_1 = t("fxs_dev_1"),
              ring_1_fxs_dev_0 = t("1") }""")
        self.assertIn("ALERT:Saved.", out)
        self.assertTrue(out.rstrip().endswith("CALLS:apply"), out[-200:])

    @unittest.skipUnless(shutil.which("luac"), "luac is not installed")
    def test_lua_sources_parse(self):
        for source in (MAP, MODAL, INOUT_MODAL, INTERNAL_MODAL, TABS):
            with self.subTest(source=source.name):
                subprocess.run(["luac", "-p", source], check=True)


if __name__ == "__main__":
    unittest.main()

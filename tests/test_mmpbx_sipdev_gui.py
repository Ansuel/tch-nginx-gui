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
local FAIL, APPLY_FAIL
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
local pn, mmpbx_pn = {}, {}
for _, name in ipairs(order) do
  local number, ring, from = profiles[name][1], profiles[name][2], profiles[name][3]
  pn[#pn + 1] = { path = "uci.mmpbxinternalnet.profile.@" .. name .. "." }
  mmpbx_pn[#mmpbx_pn + 1] = { path = "uci.mmpbx.profile.@" .. name .. "." }
  for _, kind in ipairs({"internal_map", "incoming_map"}) do
    local path = "uci.mmpbx." .. kind .. "."
    data[path] = data[path] or {}
    table.insert(data[path], entry(path .. "@" .. kind .. "_" .. name .. ".", "profile", name))
  end
  data["uci.mmpbxinternalnet.profile.@" .. name .. ".number"] = { entry("p", "number", number) }
  data["uci.mmpbxinternalnet.profile.@" .. name .. ".enabled"] = { entry("p", "enabled", "1") }
  data["uci.mmpbx.internal_map.@internal_map_" .. name .. ".device"] = { entry("p", "device", from) }
  local list = {}
  for _, dev in ipairs(ring) do list[#list + 1] = entry("p", "value", dev) end
  data["uci.mmpbx.incoming_map.@incoming_map_" .. name .. ".device."] = list
end

-- SETUP

-- proxy.set takes the one table of the Save; add and del are never expected (they fail the page).
-- FAIL set: the set returns nil and a message. APPLY_FAIL set: apply returns nil.
package.loaded["datamodel"] = {
  get = function(path) return data[path] end,
  getPN = function(path)
    if path == "uci.mmpbx.profile." then return mmpbx_pn end
    return pn
  end,
  set = function(path, value)
    assert(type(path) == "table" and value == nil, "page must send one table")
    local keys = {}
    for k, v in pairs(path) do keys[#keys + 1] = k .. "=" .. v end
    table.sort(keys)
    calls[#calls + 1] = "set " .. table.concat(keys, "&")
    if FAIL then return nil, { { errmsg = "failed" } } end
    return true
  end,
  add = function() error("page must not call add") end,
  del = function() error("page must not call del") end,
  apply = function() calls[#calls + 1] = "apply" if APPLY_FAIL then return nil, "failed" end return true end,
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
  log = function() end, ERR = 4,
}
assert(loadfile(PAGE))()
print(table.concat(out))
print("CALLS:" .. table.concat(calls, "\t"))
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
        # transformer addresses named instances as <object>.@<name>.
        self.assertIn('"rpc.mmpbx.rvsipdev.@" .. name', source)
        self.assertIn('"rpc.mmpbx.device.@" .. name', source)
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

    def test_firmware_warning_does_not_gate_the_switch(self):
        source = MODAL.read_text()
        start = source.index("    local platform = load_content")
        end = source.index("    ngx.print(", source.index("    end", start))
        block = source[start:end]
        self.assertIn('createSwitch(T"Enable SIP extensions"', source[end:])
        script = """
local T = function(s) return s end
local ui_helper = {createAlertBlock = T}
local warned
local ngx = { print = function() warned = true end }
local function render(board, firmware)
    warned = false
    local function load_content() return { board = board, firmware = firmware } end
""" + block + """
    return warned
end
assert(not render("VBNT-S", "19.4.0969-123"))
assert(render("VBNT-K", "AGTEF_2.4.5"))
assert(render("VBNT-S", "19.4.09690"))
assert(render(nil, nil))
"""
        subprocess.run(["lua", "-"], input=script, text=True, check=True)

    def test_inout_map_lists_sip_devices(self):
        source = INOUT_MODAL.read_text()
        self.assertIn('"mmpbxrvsipdev"', source)
        # the device sort needs an order for the "sip_dev_N" prefix
        self.assertIn("s = 3,", source)

    def test_internal_calls_tab_and_paths(self):
        self.assertIn('{"mmpbx-internalcalls-modal.lp", T"Internal Calls"}', TABS.read_text())
        source = INTERNAL_MODAL.read_text()
        for path in ('"uci.mmpbxinternalnet.profile."', '"uci.mmpbx.internal_map."',
                     '"uci.mmpbx.incoming_map."', '"uci.mmpbx.profile."'):
            self.assertIn(path, source)
        # transformer addresses named sections as uci.<config>.<type>.@<section>.
        self.assertNotRegex(source, r'uci\.mmpbx\.(incoming|internal)_map_')
        self.assertEqual(source.count("proxy.apply()"), 1)
        self.assertEqual(source.count("proxy.set("), 1)
        self.assertNotIn("proxy.add(", source)
        self.assertNotIn("proxy.del(", source)
        self.assertIn('"rpc.mmpbx.internalcalls.save"', source)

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
        self.assertIn("used[number]", source)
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

    def run_internal_page(self, posted_lua, setup_lua=""):
        # posted_lua: Lua body of a function(tainted) returning the post args, or "nil" for a GET
        # setup_lua: Lua run before the page; it can change data, pn, mmpbx_pn, FAIL and entry()
        script = (f"PAGE = {str(INTERNAL_MODAL)!r}\nPOSTED_FN = function(tainted) {posted_lua} end\n" +
                  INTERNAL_HARNESS.replace("-- SETUP", setup_lua))
        result = subprocess.run(["lua", "-"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_render_checks_tainted_ring_devices(self):
        html = self.run_internal_page("return nil")
        for name in ("ring_0_fxs_dev_0", "ring_0_fxs_dev_1", "ring_1_fxs_dev_0"):
            self.assertIn(f'name="{name}" value="1" checked', html)
        self.assertNotIn('name="ring_1_fxs_dev_1" value="1" checked', html)

    def test_internal_calls_render_anonymous_maps(self):
        html = self.run_internal_page("return nil", """
          for kind, field in pairs({incoming_map = "device.", internal_map = "device"}) do
            local base = "uci.mmpbx." .. kind .. "."
            local path = base .. "@" .. kind .. "[3]."
            local old = data[base][2].path
            data[base][2].path = tainted(path)
            data[path .. field], data[old .. field] = data[old .. field], nil
          end
        """)
        self.assertIn('name="ring_1_fxs_dev_0" value="1" checked', html)
        self.assertRegex(html, r'name="from_1"[^<]*.*?value="fxs_dev_1" selected')

    UNCHANGED_POST = """
            local t = tainted
            return { action = "SAVE", number_new = t(""),
              number_0 = t("100"), enabled_0 = t("1"), from_0 = t("fxs_dev_0"),
              ring_0_fxs_dev_0 = t("1"), ring_0_fxs_dev_1 = t("1"),
              number_1 = t("101"), enabled_1 = t("1"), from_1 = t("fxs_dev_1"),
              ring_1_fxs_dev_0 = t("1") }"""

    @staticmethod
    def calls_of(out):
        line = out.rstrip().rsplit("CALLS:", 1)[1]
        return line.split("\t") if line else []

    SAVE = "rpc.mmpbx.internalcalls.save"
    UNCHANGED_PAYLOAD = ("internal_profile_0|100|1|fxs_dev_0|fxs_dev_0,fxs_dev_1;"
                         "internal_profile_1|101|1|fxs_dev_1|fxs_dev_0")

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_save_is_one_set_then_one_apply(self):
        out = self.run_internal_page(self.UNCHANGED_POST)
        self.assertIn("ALERT:Saved.", out)
        self.assertEqual(self.calls_of(out), [f"set {self.SAVE}={self.UNCHANGED_PAYLOAD}", "apply"])

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_new_row_is_sent_in_the_same_set(self):
        fields = set(re.findall(r'name="(\w+)"', self.run_internal_page("return nil")))
        self.assertIn("number_new", fields)
        self.assertNotIn("delete_0", fields)
        post = self.UNCHANGED_POST.replace('number_new = t("")',
                                           'number_new = t("*55*7"), ring_new_fxs_dev_1 = t("1"), from_new = t("fxs_dev_0")')
        calls = self.calls_of(self.run_internal_page(post))
        self.assertEqual(calls, [f"set {self.SAVE}={self.UNCHANGED_PAYLOAD};new|*55*7|0|fxs_dev_0|fxs_dev_1", "apply"])

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_payload_carries_changes_and_cleared_fields(self):
        post = (self.UNCHANGED_POST.replace('number_0 = t("100"), enabled_0 = t("1")', 'number_0 = t("200")')
                                   .replace('from_1 = t("fxs_dev_1")', 'from_1 = t("")')
                                   .replace('ring_0_fxs_dev_0 = t("1"), ring_0_fxs_dev_1 = t("1")', 'ring_0_fxs_dev_1 = t("1")'))
        calls = self.calls_of(self.run_internal_page(post))
        self.assertEqual(calls[0], f"set {self.SAVE}=internal_profile_0|200|0|fxs_dev_0|fxs_dev_1;"
                                   "internal_profile_1|101|1||fxs_dev_0")

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_ring_keeps_devices_the_page_cannot_list(self):
        setup = ('data["uci.mmpbx.incoming_map.@incoming_map_internal_profile_1.device."] = '
                 '{ entry("p", "value", "fxs_dev_0"), entry("p", "value", "dect_dev_3") }')
        calls = self.calls_of(self.run_internal_page(self.UNCHANGED_POST, setup))
        self.assertIn("internal_profile_1|101|1|fxs_dev_1|fxs_dev_0,dect_dev_3", calls[0])
        post = self.UNCHANGED_POST.replace('ring_1_fxs_dev_0 = t("1")', 'ring_1_fxs_dev_1 = t("1")')
        calls = self.calls_of(self.run_internal_page(post, setup))
        self.assertIn("internal_profile_1|101|1|fxs_dev_1|fxs_dev_1,dect_dev_3", calls[0])

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_failed_set_shows_error_and_does_not_apply(self):
        post = self.UNCHANGED_POST.replace('number_0 = t("100")', 'number_0 = t("200")')
        out = self.run_internal_page(post, "FAIL = true")
        self.assertIn("ALERT:Error while saving changes", out)
        self.assertNotIn("Saved.", out)
        self.assertEqual(len(self.calls_of(out)), 1)
        self.assertNotIn("apply", self.calls_of(out))

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_failed_apply_is_not_reported_as_saved(self):
        out = self.run_internal_page(self.UNCHANGED_POST, "APPLY_FAIL = true")
        self.assertIn("ALERT:Error while applying changes", out)
        self.assertNotIn("Saved.", out)

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_invalid_input_sends_nothing(self):
        for label, post in (("charset", self.UNCHANGED_POST.replace('number_0 = t("100")', 'number_0 = t("1x")')),
                            ("duplicate", self.UNCHANGED_POST.replace('number_1 = t("101")', 'number_1 = t("100")')),
                            ("device", self.UNCHANGED_POST.replace('from_1 = t("fxs_dev_1")', 'from_1 = t("nope_dev_0")'))):
            with self.subTest(label):
                out = self.run_internal_page(post)
                self.assertIn("ALERT:", out)
                self.assertNotIn("Saved.", out)
                self.assertEqual(self.calls_of(out), [])

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_profile_unknown_to_mmpbx_is_not_listed(self):
        html = self.run_internal_page("return nil", "mmpbx_pn[2] = nil")
        self.assertIn('name="number_0"', html)
        self.assertNotIn('name="number_1"', html)
        out = self.run_internal_page(self.UNCHANGED_POST, "mmpbx_pn[2] = nil")
        self.assertEqual(self.calls_of(out)[0], f"set {self.SAVE}=internal_profile_0|100|1|fxs_dev_0|fxs_dev_0,fxs_dev_1")

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_inout_rpc_maps_declare_ten_sip_devices(self):
        for name in ("mmpbx.incomingmap.map", "mmpbx.outgoingmap.map"):
            with self.subTest(map=name):
                script = ("mapper = function() return {} end\n"
                          "register = function(m) MAP = m end\n"
                          f"assert(loadfile({str(MAP.parent.parent / 'rpc' / name)!r}))()\n"
                          "for i = 0, 9 do local p = MAP.objectType.parameters['sip_dev_' .. i]\n"
                          "  assert(p and p.access == 'readWrite' and p.type == 'boolean', i) end\n"
                          "assert(MAP.objectType.parameters.sip_dev_10 == nil)\n"
                          "assert(MAP.objectType.parameters.fxs_dev_0)")
                result = subprocess.run(["lua", "-"], input=script, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_inout_map_headers_are_escaped(self):
        source = INOUT_MODAL.read_text()
        self.assertEqual(source.count('format("<th>%s</th>", html_escape(v.header))'), 2)

    def test_internal_calls_lists_19_4_dect_devices(self):
        self.assertIn('"mmpbxdectdev"', INTERNAL_MODAL.read_text())

    def test_default_config_matches_stock_server_options(self):
        default = (GUI / "usr/share/modgui/mmpbxrvsipdev/mmpbxrvsipdev.default").read_text()
        self.assertIn("\toption user_friendly_name 'SIP Server'\n", default)
        self.assertIn("\toption x_reason_answered 'answered'\n", default)

    def test_default_trace_level_does_not_log_sip_messages(self):
        default = (GUI / "usr/share/modgui/mmpbxrvsipdev/mmpbxrvsipdev.default").read_text()
        self.assertIn("\toption trace_level '2'\n", default)
        self.assertIn("\toption radvision_trace_level '2'\n", default)

    def test_trace_fields_accept_only_0_to_4(self):
        source = MODAL.read_text()
        for field in GLOBAL_OPTIONS:
            self.assertIn(f"{field} = post_helper.getValidateNumberInRange(0, 4),", source)

    @unittest.skipUnless(shutil.which("luac"), "luac is not installed")
    def test_lua_sources_parse(self):
        for source in (MAP, MODAL, INOUT_MODAL, INTERNAL_MODAL, TABS):
            with self.subTest(source=source.name):
                subprocess.run(["luac", "-p", source], check=True)


if __name__ == "__main__":
    unittest.main()

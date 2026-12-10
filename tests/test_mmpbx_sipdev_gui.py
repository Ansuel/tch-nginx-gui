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
local FAIL, serial = nil, 10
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
  data["uci.mmpbx.internal_map.@internal_map_" .. name .. ".profile"] = { entry("p", "profile", name) }
  data["uci.mmpbx.incoming_map.@incoming_map_" .. name .. ".profile"] = { entry("p", "profile", name) }
  data["uci.mmpbxinternalnet.profile.@" .. name .. ".number"] = { entry("p", "number", number) }
  data["uci.mmpbxinternalnet.profile.@" .. name .. ".enabled"] = { entry("p", "enabled", "1") }
  data["uci.mmpbx.internal_map.@internal_map_" .. name .. ".device"] = { entry("p", "device", from) }
  local list = {}
  for _, dev in ipairs(ring) do list[#list + 1] = entry("p", "value", dev) end
  data["uci.mmpbx.incoming_map.@incoming_map_" .. name .. ".device."] = list
end

-- mmpbx services: a multi-profile list, a list without internal profiles, a single-profile list.
local services = {
  service_clip = { "sip_profile_0", "internal_profile_0", "internal_profile_1" },
  service_hold_internal_profile = { "internal_profile_0", "internal_profile_1", "builtin_internal_profile" },
  service_hold = { "sip_profile_0" },
  service_only_zero = { "internal_profile_0", "sip_profile_1" },
  service_dnd_internal_profile_1 = { "internal_profile_1" },
}
local service_pn = {}
for name, list in pairs(services) do
  service_pn[#service_pn + 1] = { path = "uci.mmpbx.service.@" .. name .. "." }
  local items = {}
  for _, p in ipairs(list) do items[#items + 1] = entry("p", "value", p) end
  data["uci.mmpbx.service.@" .. name .. ".profile."] = items
end

-- SETUP

-- A write fails when FAIL occurs in its path. add() returns the section name, or an index for a list.
package.loaded["datamodel"] = {
  get = function(path) return data[path] end,
  getPN = function(path)
    if path == "uci.mmpbx.profile." then return mmpbx_pn end
    if path == "uci.mmpbx.service." then return service_pn end
    return pn
  end,
  set = function(path, value)
    calls[#calls + 1] = "set " .. path .. "=" .. tostring(value)
    if FAIL and path:find(FAIL, 1, true) then return nil, "failed" end
    return true
  end,
  add = function(path, name)
    calls[#calls + 1] = "add " .. path .. (name or "")
    if FAIL and path:find(FAIL, 1, true) then return nil, "failed" end
    if name then return name end
    serial = serial + 1
    return "k" .. serial
  end,
  del = function(path) calls[#calls + 1] = "del " .. path return true end,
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
print("CALLS:" .. table.concat(calls, ";"))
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
        self.assertIn('"internal_profile_" .. free_n', source)
        # transformer addresses named sections as uci.<config>.<type>.@<section>.
        self.assertNotRegex(source, r'uci\.mmpbx\.(incoming|internal)_map_')
        self.assertEqual(source.count("proxy.apply()"), 1)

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
        return line.split(";") if line else []

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_unchanged_save_writes_nothing(self):
        out = self.run_internal_page(self.UNCHANGED_POST)
        self.assertIn("ALERT:Saved.", out)
        self.assertEqual(self.calls_of(out), ["apply"])

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_new_row_uses_the_rendered_field_names(self):
        fields = set(re.findall(r'name="(\w+)"', self.run_internal_page("return nil")))
        self.assertIn("number_new", fields)
        self.assertNotIn("delete_0", fields)
        post = self.UNCHANGED_POST.replace('number_new = t("")', 'number_new = t("*55*7"), ring_new_fxs_dev_1 = t("1")')
        calls = self.calls_of(self.run_internal_page(post))
        for expected in ("add uci.mmpbxinternalnet.profile.internal_profile_2",
                         "set uci.mmpbxinternalnet.profile.@internal_profile_2.number=*55*7",
                         "set uci.mmpbx.profile.@internal_profile_2.config=mmpbxinternalnet",
                         "set uci.mmpbx.incoming_map.@incoming_map_internal_profile_2.profile=internal_profile_2"):
            self.assertIn(expected, calls)
        # the list item is addressed by the index that add() returned
        self.assertIn("set uci.mmpbx.incoming_map.@incoming_map_internal_profile_2.device.@k11.value=fxs_dev_1", calls)
        # no "Calls from": no internal_map, like the stock profiles without a device
        self.assertFalse([c for c in calls if "internal_map" in c])
        self.assertEqual(calls[-1], "apply")

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_new_row_without_rings_still_gets_an_incoming_map(self):
        post = self.UNCHANGED_POST.replace('number_new = t("")', 'number_new = t("*55*7")')
        calls = self.calls_of(self.run_internal_page(post))
        self.assertIn("add uci.mmpbx.incoming_map.incoming_map_internal_profile_2", calls)
        self.assertIn("set uci.mmpbx.incoming_map.@incoming_map_internal_profile_2.profile=internal_profile_2", calls)
        self.assertEqual(calls.count("add uci.mmpbx.incoming_map.incoming_map_internal_profile_2"), 1)

    @staticmethod
    def service_writes(calls, service):
        base = f"uci.mmpbx.service.@{service}.profile."
        return [c for c in calls if base in c]

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_new_profile_joins_the_services_of_the_reference_profile(self):
        post = self.UNCHANGED_POST.replace('number_new = t("")', 'number_new = t("*55*7")')
        calls = self.calls_of(self.run_internal_page(post))
        # reference = internal_profile_0 (lowest with an internal_map): lists that hold it get the new profile
        for service, kept in (("service_clip", ["sip_profile_0", "internal_profile_0", "internal_profile_1"]),
                              ("service_hold_internal_profile",
                               ["internal_profile_0", "internal_profile_1", "builtin_internal_profile"]),
                              ("service_only_zero", ["internal_profile_0", "sip_profile_1"])):
            with self.subTest(service=service):
                writes = self.service_writes(calls, service)
                self.assertEqual([c.split("=")[-1] for c in writes if c.startswith("set")],
                                 kept + ["internal_profile_2"])
        # lists without the reference profile and single-profile lists (per-profile services) stay untouched
        for service in ("service_hold", "service_dnd_internal_profile_1"):
            self.assertEqual(self.service_writes(calls, service), [])
        self.assertEqual(calls[-1], "apply")

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_service_reference_skips_profile_without_internal_map(self):
        setup = 'data["uci.mmpbx.internal_map.@internal_map_internal_profile_0.profile"] = nil'
        post = self.UNCHANGED_POST.replace('number_new = t("")', 'number_new = t("*55*7")')
        calls = self.calls_of(self.run_internal_page(post, setup))
        # reference = internal_profile_1: service_only_zero lacks it
        self.assertEqual(self.service_writes(calls, "service_only_zero"), [])
        self.assertTrue(self.service_writes(calls, "service_clip"))

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_service_list_failure_does_not_apply(self):
        post = self.UNCHANGED_POST.replace('number_new = t("")', 'number_new = t("*55*7")')
        out = self.run_internal_page(post, 'FAIL = "uci.mmpbx.service."')
        self.assertIn("ALERT:Error while saving changes", out)
        self.assertNotIn("apply", self.calls_of(out))

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_profile_unknown_to_mmpbx_is_not_listed(self):
        html = self.run_internal_page("return nil", "mmpbx_pn[2] = nil")
        self.assertIn('name="number_0"', html)
        self.assertNotIn('name="number_1"', html)

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_write_creates_missing_maps(self):
        setup = ('data["uci.mmpbx.internal_map.@internal_map_internal_profile_1.profile"] = nil\n'
                 'data["uci.mmpbx.incoming_map.@incoming_map_internal_profile_1.profile"] = nil')
        post = self.UNCHANGED_POST.replace('from_1 = t("fxs_dev_1")', 'from_1 = t("fxs_dev_0")') \
                                  .replace('ring_1_fxs_dev_0 = t("1")', 'ring_1_fxs_dev_1 = t("1")')
        calls = self.calls_of(self.run_internal_page(post, setup))
        for expected in ("add uci.mmpbx.internal_map.internal_map_internal_profile_1",
                         "set uci.mmpbx.internal_map.@internal_map_internal_profile_1.profile=internal_profile_1",
                         "set uci.mmpbx.internal_map.@internal_map_internal_profile_1.device=fxs_dev_0",
                         "add uci.mmpbx.incoming_map.incoming_map_internal_profile_1",
                         "set uci.mmpbx.incoming_map.@incoming_map_internal_profile_1.profile=internal_profile_1"):
            self.assertIn(expected, calls)

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_failed_write_shows_error_and_does_not_apply(self):
        post = self.UNCHANGED_POST.replace('number_0 = t("100")', 'number_0 = t("200")')
        out = self.run_internal_page(post, 'FAIL = "internalnet.profile.@internal_profile_0.number"')
        self.assertIn("ALERT:Error while saving changes", out)
        self.assertNotIn("Saved.", out)
        self.assertNotIn("apply", self.calls_of(out))

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_ring_save_keeps_devices_without_a_checkbox(self):
        setup = ('data["uci.mmpbx.incoming_map.@incoming_map_internal_profile_1.device."] = '
                 '{ entry("p", "value", "fxs_dev_0"), entry("p", "value", "dect_dev_3") }')
        post = self.UNCHANGED_POST.replace('ring_1_fxs_dev_0 = t("1")', 'ring_1_fxs_dev_1 = t("1")')
        calls = self.calls_of(self.run_internal_page(post, setup))
        self.assertEqual(sorted(c.split("=")[-1] for c in calls if ".device.@k" in c), ["dect_dev_3", "fxs_dev_1"])
        # an unchanged save keeps the unlisted device too, without a write
        out = self.run_internal_page(self.UNCHANGED_POST, setup)
        self.assertEqual(self.calls_of(out), ["apply"])

    @unittest.skipUnless(shutil.which("lua"), "lua is not installed")
    def test_internal_calls_clearing_calls_from_deletes_the_internal_map(self):
        post = self.UNCHANGED_POST.replace('from_1 = t("fxs_dev_1")', 'from_1 = t("")')
        calls = self.calls_of(self.run_internal_page(post))
        self.assertIn("del uci.mmpbx.internal_map.@internal_map_internal_profile_1.", calls)
        self.assertFalse([c for c in calls if c.endswith(".device=")])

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

    @unittest.skipUnless(shutil.which("luac"), "luac is not installed")
    def test_lua_sources_parse(self):
        for source in (MAP, MODAL, INOUT_MODAL, INTERNAL_MODAL, TABS):
            with self.subTest(source=source.name):
                subprocess.run(["luac", "-p", source], check=True)


if __name__ == "__main__":
    unittest.main()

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

    @unittest.skipUnless(shutil.which("luac"), "luac is not installed")
    def test_lua_sources_parse(self):
        for source in (MAP, MODAL, INOUT_MODAL, INTERNAL_MODAL, TABS):
            with self.subTest(source=source.name):
                subprocess.run(["luac", "-p", source], check=True)


if __name__ == "__main__":
    unittest.main()

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / "decompressed/gui_file"
MAP = GUI / "usr/share/transformer/mappings/uci/mmpbxrvsipdev.map"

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

    @unittest.skipUnless(shutil.which("luac"), "luac is not installed")
    def test_lua_sources_parse(self):
        subprocess.run(["luac", "-p", MAP], check=True)


if __name__ == "__main__":
    unittest.main()

"""Exercise the Quantenna readiness gate without starting a real agent."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

LAUNCHER = (Path(__file__).resolve().parents[1] /
            "decompressed/gui_file/usr/share/modgui/easymesh/quantenna-agent.sh")


class QuantennaAgent(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env = {**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}"}
        self.put("uptime", "10.0 0\n")
        self.launcher = self.put("launcher", LAUNCHER.read_text().replace("/proc/uptime", str(self.root / "uptime")))
        self.put("uci", """case "$3" in
    multiap.agent.bss_list) echo wl0,wl1 ;;
    wireless.wl0.device) echo radio_2G ;;
    wireless.wl1.device) echo radio_5G ;;
    wireless.radio_5G.type) echo quantenna ;;
    wireless.radio_5G.state) echo 1 ;;
    wireless.wl1.state) echo "${BSS_ENABLED:-1}" ;;
esac
""")
        self.put("ubus", """echo poll >> events
if [ -f ready ]; then echo ready; else echo booting; fi
""")
        self.put("jsonfilter", """read -r state || :
case "$2:$state" in
    @.wl1.oper_state:ready|@.wl1.oper_state:booting) echo 1 ;;
    @.wl1.bssid:ready) echo 02:00:00:00:00:01 ;;
    @.wl1.bssid:booting) echo 00:00:00:00:00:00 ;;
esac
""")
        self.put("sleep", """echo sleep >> events
if [ "$TIMEOUT" != 1 ]; then touch ready; fi
echo '101.0 0' > uptime
""")
        self.put("logger", "echo timeout >> events\n")
        self.put("agent", 'printf "agent %s\\n" "$*" >> events\n')

    def put(self, name, content):
        path = self.root / name
        path.write_text("#!/bin/sh\n" + content if name in
                        {"uci", "ubus", "jsonfilter", "sleep", "logger", "agent"} else content)
        path.chmod(0o755)
        return path

    def launch(self, **env):
        subprocess.run(["sh", str(self.launcher), str(self.root / "agent"), "-m", "ubus"],
                       cwd=self.root, env={**self.env, **env}, check=True, timeout=5)
        return (self.root / "events").read_text().splitlines()

    def test_waits_for_the_bssid_then_preserves_the_native_command(self):
        self.assertEqual(self.launch(), ["poll", "sleep", "poll", "agent -m ubus"])

    def test_disabled_quantenna_never_delays_agent(self):
        self.assertEqual(self.launch(BSS_ENABLED="0"), ["agent -m ubus"])

    def test_unavailable_quantenna_has_a_bounded_wait(self):
        self.assertEqual(self.launch(TIMEOUT="1"),
                         ["poll", "sleep", "poll", "timeout", "agent -m ubus"])

    def test_installer_is_idempotent_and_preserves_service_mode(self):
        service = self.put("multiap_agent", "#!/bin/sh\n  procd_set_param command /usr/bin/multiap_agent -m ubus\n")
        self.put("quantenna", "#!/bin/sh\n")
        source = self.launcher.read_text().replace("/etc/init.d/multiap_agent", str(service))
        source = source.replace("/etc/init.d/quantenna", str(self.root / "quantenna"))
        self.launcher.write_text(source)
        for _ in range(2):
            subprocess.run(["sh", str(self.launcher), "--install"], cwd=self.root, env=self.env,
                           check=True, timeout=5)
        self.assertEqual(service.read_text().count("quantenna-agent.sh"), 1)
        self.assertIn(" /usr/bin/multiap_agent -m ubus\n", service.read_text())
        self.assertEqual(service.stat().st_mode & 0o777, 0o755)


if __name__ == "__main__":
    unittest.main()

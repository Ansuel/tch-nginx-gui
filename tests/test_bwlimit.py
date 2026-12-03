"""Per-device bandwidth limiter: engine (tc commands), modal logic and wiring."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'decompressed/gui_file'
ENGINE = ROOT / 'usr/share/transformer/scripts/bwlimit.sh'
MODAL = ROOT / 'www/docroot/modals/bwlimit-modal.lp'
LUA = shutil.which('lua5.1') or shutil.which('luajit') or shutil.which('lua')


class Engine(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        self.fix = self.tmp / 'fix'
        self.fix.mkdir()
        self.tclog = self.tmp / 'tc.log'
        self.fclog = self.tmp / 'fc.log'
        self.tclog.write_text('')
        self.fclog.write_text('')
        self.stub('tc', 'echo "$*" >> "$TCLOG"\n'
                        'case "$*" in\n'
                        '  "qdisc show dev "*) cat "$FIX/qdisc_show" 2>/dev/null ;;\n'
                        '  *fq_codel*) [ -f "$FIX/no_fq_codel" ] && exit 2 ;;\n'
                        '  *"qdisc replace"*) [ -f "$FIX/replace_fails" ] && { echo "RTNETLINK: no htb"; exit 2; } ;;\n'
                        '  *"qdisc add dev"*ingress*) [ -f "$FIX/ingress_fails" ] && exit 2 ;;\n'
                        'esac\nexit 0')
        self.stub('ip', '[ -f "$FIX/no_link" ] && exit 1\nexit 0')
        self.stub('logger', 'exit 0')
        self.stub('fcctl', 'echo "$*" >> "$FCLOG"')
        self.stub('uci', r'''
[ "$1" = "-q" ] && shift
case "$1" in
  show) grep "^bwlimit\.[^.=]*=device$" "$FIX/uci" ;;
  get) grep "^$2=" "$FIX/uci" | head -n 1 | cut -d= -f2- ;;
esac
exit 0''')
        self.config()

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def config(self, enabled='1', devices=(), extra=''):
        lines = ['bwlimit.config.enabled=%s' % enabled, 'bwlimit.config.lan_if=br-lan', extra]
        for name, options in devices:
            lines.append('bwlimit.%s=device' % name)
            for key, value in options.items():
                lines.append('bwlimit.%s.%s=%s' % (name, key, value))
        (self.fix / 'uci').write_text('\n'.join(l for l in lines if l) + '\n')

    def run_engine(self, command='apply', tc=True):
        env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'], FIX=str(self.fix),
                   TCLOG=str(self.tclog), FCLOG=str(self.fclog), BWLIMIT_STATE=str(self.tmp),
                   BWLIMIT_STATUS=str(self.tmp / 'status'),
                   BWLIMIT_SYSNET=str(self.tmp / 'sysnet'),
                   TC_BIN=str(self.bin / 'tc') if tc else str(self.bin / 'missing-tc'))
        result = subprocess.run(['sh', str(ENGINE), command], env=env, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def tc(self):
        return [l for l in self.tclog.read_text().splitlines() if not l.startswith('qdisc show')]

    def status(self):
        out = {}
        for line in (self.tmp / 'status').read_text().splitlines():
            key, _, value = line.partition('=')
            out[key] = value
        return out

    def two_devices(self):
        return [('m_aabbccddeeff', {'mac': 'AA:BB:CC:DD:EE:FF', 'down': '20', 'up': '5', 'enabled': '1'}),
                ('m_001122334455', {'mac': '00:11:22:33:44:55', 'down': '0.5', 'up': '', 'enabled': '1'})]

    def test_download_shaping_uses_htb_classes_matched_on_the_destination_mac(self):
        self.config(devices=self.two_devices())
        self.run_engine()
        cmds = self.tc()
        self.assertIn('qdisc replace dev br-lan root handle 7000: htb default ffff', cmds)
        self.assertIn('class add dev br-lan parent 7000: classid 7000:1 htb rate 10000mbit', cmds)
        self.assertIn('class add dev br-lan parent 7000:1 classid 7000:11 htb rate 20000kbit ceil 20000kbit quantum 1514', cmds)
        self.assertIn('class add dev br-lan parent 7000:1 classid 7000:12 htb rate 500kbit ceil 500kbit quantum 1514', cmds)
        # destination MAC: bytes 0-1 at -14, bytes 2-5 at -12 (lowercase, whatever the case in the config)
        self.assertIn('filter add dev br-lan parent 7000: protocol all prio 7000 u32 '
                      'match u16 0xaabb 0xffff at -14 match u32 0xccddeeff 0xffffffff at -12 flowid 7000:11', cmds)
        self.assertIn('filter add dev br-lan parent 7000: protocol all prio 7000 u32 '
                      'match u16 0x0011 0xffff at -14 match u32 0x22334455 0xffffffff at -12 flowid 7000:12', cmds)
        self.assertTrue(any(c.startswith('qdisc add dev br-lan parent 7000:11 handle 8001: fq_codel') for c in cmds))

    def test_upload_is_policed_on_the_ingress_by_source_mac(self):
        self.config(devices=self.two_devices())
        self.run_engine()
        cmds = self.tc()
        self.assertIn('qdisc add dev br-lan handle ffff: ingress', cmds)
        # source MAC: bytes 0-3 at -8, bytes 4-5 at -4
        self.assertIn('filter add dev br-lan parent ffff: protocol all prio 7000 u32 '
                      'match u32 0xaabbccdd 0xffffffff at -8 match u16 0xeeff 0xffff at -4 '
                      'police rate 5000kbit burst 62500 drop flowid :1', cmds)
        # the second device has no upload limit: no police filter for it
        self.assertFalse([c for c in cmds if 'police' in c and '0x0011' in c])
        self.assertTrue((self.tmp / 'bwlimit.ingress.br-lan').exists())

    def test_bridge_ports_are_shaped_when_present(self):
        for port in ('eth0', 'wl0'):
            (self.tmp / 'sysnet' / 'br-lan' / 'brif' / port).mkdir(parents=True)
        self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'down': '10', 'up': '5'})])
        self.run_engine()
        cmds = self.tc()
        for port in ('eth0', 'wl0'):
            self.assertIn('qdisc replace dev %s root handle 7000: htb default ffff' % port, cmds)
            self.assertIn('qdisc add dev %s handle ffff: ingress' % port, cmds)
            self.assertTrue((self.tmp / ('bwlimit.ingress.%s' % port)).exists())
        self.assertFalse([c for c in cmds if 'dev br-lan' in c and ('replace' in c or 'add' in c)])

    def test_only_the_directions_that_are_limited_are_set_up(self):
        self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'down': '10', 'up': ''})])
        self.run_engine()
        self.assertFalse([c for c in self.tc() if 'ingress' in c and 'add' in c])
        self.tclog.write_text('')
        self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'down': '', 'up': '10'})])
        self.run_engine()
        self.assertFalse([c for c in self.tc() if 'htb' in c or c.startswith('class')])
        self.assertTrue([c for c in self.tc() if 'police' in c])

    def test_burst_is_about_100ms_of_traffic_within_bounds(self):
        for up, burst in (('1', '32768'), ('100', '1250000'), ('10000', '4194304')):
            self.tclog.write_text('')
            self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'up': up})])
            self.run_engine()
            self.assertTrue([c for c in self.tc() if 'burst %s drop' % burst in c], (up, self.tc()))

    def test_status_and_fast_cache_while_limits_are_active(self):
        self.config(devices=self.two_devices())
        self.run_engine()
        self.assertEqual(self.status()['state'], 'active')
        self.assertEqual(self.status()['rules'], '2')
        self.assertEqual(self.fclog.read_text().split('\n')[:2], ['disable', 'flush'])
        self.assertTrue((self.tmp / 'bwlimit.fastcache').exists())
        # a second apply does not turn it off twice, only flushes the flows again
        self.fclog.write_text('')
        self.run_engine()
        self.assertEqual(self.fclog.read_text().split(), ['flush'])

    def test_fast_cache_is_left_alone_when_the_option_is_off(self):
        self.config(devices=self.two_devices(), extra='bwlimit.config.disable_fastcache=0')
        self.run_engine()
        self.assertEqual(self.fclog.read_text(), '')
        self.assertEqual(self.status()['state'], 'active')

    def test_disabling_removes_only_our_objects_and_restores_fast_cache(self):
        self.config(devices=self.two_devices())
        self.run_engine()
        self.tclog.write_text('')
        self.fclog.write_text('')
        (self.fix / 'qdisc_show').write_text('qdisc htb 7000: root refcnt 2 r2q 10 default 0xffff\n')
        self.config(enabled='0', devices=self.two_devices())
        self.run_engine()
        cmds = self.tc()
        self.assertIn('qdisc del dev br-lan root', cmds)
        self.assertIn('filter del dev br-lan parent ffff: prio 7000', cmds)
        self.assertIn('qdisc del dev br-lan ingress', cmds)
        self.assertFalse([c for c in cmds if c.startswith('class add') or 'replace' in c])
        self.assertEqual(self.fclog.read_text().split(), ['enable'])
        self.assertFalse((self.tmp / 'bwlimit.fastcache').exists())
        self.assertEqual(self.status()['state'], 'inactive')

    def test_fast_cache_stays_off_if_the_user_turned_it_off_in_the_gui(self):
        self.config(devices=self.two_devices())
        self.run_engine()
        self.fclog.write_text('')
        (self.fix / 'uci').write_text((self.fix / 'uci').read_text().replace('enabled=1\n', 'enabled=0\n', 1)
                                      + 'fcctlsettings.state.enabled=0\n')
        self.run_engine()
        self.assertNotIn('enable', self.fclog.read_text().split())

    def test_nothing_to_limit_means_inactive(self):
        self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'down': '', 'up': '0'})])
        self.run_engine()
        self.assertEqual(self.status()['state'], 'inactive')
        self.assertFalse([c for c in self.tc() if 'replace' in c or 'police' in c])
        self.assertEqual(self.fclog.read_text(), '')

    def test_invalid_and_disabled_rules_are_ignored(self):
        self.config(devices=[
            ('bad_mac', {'mac': 'not-a-mac', 'down': '10'}),
            ('short', {'mac': 'aa:bb:cc:dd:ee', 'down': '10'}),
            ('text', {'mac': 'aa:aa:aa:aa:aa:01', 'down': 'abc', 'up': '1.2.3'}),
            ('tiny', {'mac': 'aa:aa:aa:aa:aa:02', 'down': '0.001'}),
            ('off', {'mac': 'aa:aa:aa:aa:aa:03', 'down': '10', 'enabled': '0'}),
            ('good', {'mac': 'aa:aa:aa:aa:aa:04', 'down': '3'}),
        ])
        self.run_engine()
        cmds = self.tc()
        self.assertEqual(len([c for c in cmds if c.startswith('class add') and 'htb rate 3000kbit' in c]), 1)
        self.assertEqual(len([c for c in cmds if c.startswith('filter add')]), 1)
        self.assertEqual(self.status()['rules'], '1')

    def test_a_foreign_shaper_is_never_replaced_but_uploads_are_still_limited(self):
        (self.fix / 'qdisc_show').write_text('qdisc htb 1: root refcnt 2 r2q 10 default 0x20\n')
        self.config(devices=self.two_devices())
        self.run_engine()
        cmds = self.tc()
        self.assertFalse([c for c in cmds if 'replace' in c or c.startswith('class add')])
        self.assertNotIn('qdisc del dev br-lan root', cmds)
        self.assertTrue([c for c in cmds if 'police' in c])
        self.assertEqual(self.status()['state'], 'error')
        self.assertIn('another traffic shaper', self.status()['message'])

    def test_an_existing_ingress_qdisc_is_shared_not_removed(self):
        (self.fix / 'qdisc_show').write_text('qdisc noqueue 0: root refcnt 2\nqdisc ingress ffff: parent ffff:fff1 ----------------\n')
        self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'up': '5'})])
        self.run_engine()
        self.assertNotIn('qdisc add dev br-lan handle ffff: ingress', self.tc())
        self.assertFalse((self.tmp / 'bwlimit.ingress.br-lan').exists())
        self.tclog.write_text('')
        self.config(enabled='0')
        self.run_engine()
        self.assertIn('filter del dev br-lan parent ffff: prio 7000', self.tc())
        self.assertNotIn('qdisc del dev br-lan ingress', self.tc())

    def test_default_qdiscs_can_be_replaced(self):
        for default in ('qdisc noqueue 0: root refcnt 2', 'qdisc pfifo_fast 0: root refcnt 2 bands 3',
                        'qdisc fq_codel 0: root refcnt 2 limit 10240p'):
            (self.fix / 'qdisc_show').write_text(default + '\n')
            self.tclog.write_text('')
            self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'down': '5'})])
            self.run_engine()
            self.assertTrue([c for c in self.tc() if 'qdisc replace dev br-lan root handle 7000: htb' in c], default)

    def test_leaf_qdisc_falls_back_to_sfq(self):
        (self.fix / 'no_fq_codel').write_text('')
        self.config(devices=[('a', {'mac': 'aa:aa:aa:aa:aa:01', 'down': '5'})])
        self.run_engine()
        self.assertTrue([c for c in self.tc() if 'handle 8001: sfq' in c])

    def test_failures_are_reported_not_fatal(self):
        self.config(devices=self.two_devices())
        (self.fix / 'replace_fails').write_text('')
        self.run_engine()
        self.assertEqual(self.status()['state'], 'error')
        self.assertIn('download shaper', self.status()['message'])
        (self.fix / 'replace_fails').unlink()
        self.tclog.write_text('')
        (self.fix / 'ingress_fails').write_text('')
        self.run_engine()
        self.assertEqual(self.status()['state'], 'error')
        self.assertIn('upload limiter', self.status()['message'])
        self.assertIn('qdisc del dev br-lan ingress', self.tc()) if (self.tmp / 'bwlimit.ingress.br-lan').exists() else None

    def test_missing_tc_or_interface_is_reported(self):
        self.config(devices=self.two_devices())
        self.run_engine(tc=False)
        self.assertEqual(self.status()['state'], 'error')
        self.assertIn('tc not found', self.status()['message'])
        (self.fix / 'no_link').write_text('')
        self.run_engine()
        self.assertIn('not found', self.status()['message'])
        self.assertEqual(self.tc(), [])

    def test_stop_and_usage(self):
        self.config(devices=self.two_devices())
        self.run_engine()
        self.tclog.write_text('')
        self.run_engine('stop')
        self.assertEqual(self.status()['state'], 'inactive')
        self.assertIn('filter del dev br-lan parent ffff: prio 7000', self.tc())
        result = subprocess.run(['sh', str(ENGINE), 'bogus'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)

    def test_apply_is_idempotent(self):
        self.config(devices=self.two_devices())
        self.run_engine()
        first = self.tc()
        self.tclog.write_text('')
        self.run_engine()
        again = self.tc()
        # same creation commands again, always preceded by our own teardown
        self.assertEqual([c for c in again if not c.startswith(('qdisc del', 'filter del'))],
                         [c for c in first if not c.startswith(('qdisc del', 'filter del'))])


@unittest.skipUnless(LUA, 'Lua required')
class ModalLogic(unittest.TestCase):
    PRELUDE = r"""
local match, gsub, lower, format = string.match, string.gsub, string.lower, string.format
local sort, concat = table.sort, table.concat
local tonumber, tostring, ipairs = tonumber, tostring, ipairs
T = function(v) return v end
local DEVICE_PATH = "uci.bwlimit.device."
local MAX_MBIT = 10000

local fixtures = {hosts = {}, saved = {}}
local content_helper = {getMatchedContent = function(path)
  if path == "rpc.hosts.host." then return fixtures.hosts end
  if path == "uci.bwlimit.device.@." then return fixtures.saved end
end}
local writes, fail_add = {}, false
local proxy = {
  add = function(path, name) writes[#writes + 1] = "add " .. path .. " " .. name
    if fail_add then return nil, "denied" end return name end,
  set = function(path, value) writes[#writes + 1] = "set " .. path .. " " .. value return true end,
  del = function(path) writes[#writes + 1] = "del " .. path return true end,
}
"""

    def block(self):
        text = MODAL.read_text()
        return text[text.index('-- BEGIN bwlimit logic'):text.index('-- END bwlimit logic')]

    def run_case(self, body):
        script = self.PRELUDE + self.block() + body
        result = subprocess.run([LUA, '-'], input=script, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_parse_limit(self):
        self.run_case(r"""
local function same(input, expected) local got = parseLimit(input) assert(got == expected, tostring(input) .. ' -> ' .. tostring(got)) end
same("", ""); same("  ", ""); same("0", ""); same("0.0", ""); same("20", "20"); same(" 5 ", "5")
same("0.50", "0.5"); same("5.", "5"); same("10000", "10000"); same("0.01", "0.01")
same("abc", nil); same("-5", nil); same("1e3", nil); same("1,5", nil); same(".5", nil)
same("10001", nil); same("0.001", nil); same("5 6", nil); same("<b>", nil)
""")

    def test_rows_merge_connected_and_saved_devices_online_first(self):
        self.run_case(r"""
fixtures.hosts = {
  {MACAddress = "AA:BB:CC:00:00:02", FriendlyName = "Zeta TV", IPAddress = "192.168.1.20", State = "1"},
  {MACAddress = "aa:bb:cc:00:00:01", FriendlyName = "", HostName = "alpha", IPAddress = "192.168.1.10", State = "1"},
  {MACAddress = "aa:bb:cc:00:00:01", FriendlyName = "dup", State = "1"},
  {MACAddress = "", FriendlyName = "no mac", State = "1"},
  {MACAddress = "zz:bb:cc:00:00:09", FriendlyName = "bad mac", State = "1"},
  {MACAddress = "aa:bb:cc:00:00:03", FriendlyName = "Phone", IPAddress = "192.168.1.30", State = "0"},
}
fixtures.saved = {
  {paramindex = "m_aabbcc000002", mac = "aa:bb:cc:00:00:02", name = "Zeta TV", down = "20", up = "5"},
  {paramindex = "custom", mac = "AA:BB:CC:00:00:99", name = "Old laptop", down = "", up = "2"},
  {paramindex = "broken", mac = "nonsense", down = "1"},
}
local rows, order = buildRows()
local names = {}
for _, id in ipairs(order) do names[#names + 1] = id end
assert(concat(names, ",") == "aabbcc000001,aabbcc000002,aabbcc000099,aabbcc000003", concat(names, ","))
assert(rows.aabbcc000001.name == "alpha" and rows.aabbcc000001.ip == "192.168.1.10" and rows.aabbcc000001.online)
assert(rows.aabbcc000002.down == "20" and rows.aabbcc000002.up == "5" and rows.aabbcc000002.section == "m_aabbcc000002")
assert(rows.aabbcc000002.mac == "aa:bb:cc:00:00:02")
assert(not rows.aabbcc000003.online and rows.aabbcc000003.down == "" and not rows.aabbcc000003.saved)
assert(rows.aabbcc000099.section == "custom" and not rows.aabbcc000099.online and rows.aabbcc000099.up == "2")
""")

    def test_new_limits_are_added_with_every_field(self):
        self.run_case(r"""
fixtures.hosts = {{MACAddress = "aa:bb:cc:00:00:01", FriendlyName = "Alpha", State = "1"}}
local rows = buildRows()
local changed, errors = saveDevices({down_aabbcc000001 = " 20 ", up_aabbcc000001 = "0.5", action = "SAVE"}, rows)
assert(changed and #errors == 0)
local expected = {
  "add uci.bwlimit.device. m_aabbcc000001",
  "set uci.bwlimit.device.@m_aabbcc000001.mac aa:bb:cc:00:00:01",
  "set uci.bwlimit.device.@m_aabbcc000001.enabled 1",
  "set uci.bwlimit.device.@m_aabbcc000001.down 20",
  "set uci.bwlimit.device.@m_aabbcc000001.up 0.5",
  "set uci.bwlimit.device.@m_aabbcc000001.name Alpha",
}
assert(concat(writes, "|") == concat(expected, "|"), concat(writes, "|"))
""")

    def test_unchanged_rows_write_nothing_and_cleared_rows_are_deleted(self):
        self.run_case(r"""
fixtures.hosts = {{MACAddress = "aa:bb:cc:00:00:01", FriendlyName = "Alpha", State = "1"},
                  {MACAddress = "aa:bb:cc:00:00:02", FriendlyName = "Beta", State = "1"},
                  {MACAddress = "aa:bb:cc:00:00:03", FriendlyName = "Gamma", State = "1"}}
fixtures.saved = {{paramindex = "oldname", mac = "aa:bb:cc:00:00:01", name = "Alpha", down = "20", up = "5"},
                  {paramindex = "m_aabbcc000002", mac = "aa:bb:cc:00:00:02", name = "Beta", down = "9", up = ""}}
local rows = buildRows()
local changed = saveDevices({down_aabbcc000001 = "20", up_aabbcc000001 = "5",
                             down_aabbcc000002 = "9", up_aabbcc000002 = "",
                             down_aabbcc000003 = "", up_aabbcc000003 = ""}, rows)
assert(not changed and #writes == 0, concat(writes, "|"))
-- clearing both fields removes the rule (using the section name found in the config); a never-saved row is ignored
changed = saveDevices({down_aabbcc000001 = "", up_aabbcc000001 = "0", down_aabbcc000002 = "9", up_aabbcc000002 = "",
                       down_aabbcc000003 = "", up_aabbcc000003 = ""}, rows)
assert(changed and concat(writes, "|") == "del uci.bwlimit.device.@oldname.", concat(writes, "|"))
-- changing one value only sets that value
writes = {}
changed = saveDevices({down_aabbcc000002 = "9", up_aabbcc000002 = "3"}, rows)
assert(changed and concat(writes, "|") == "set uci.bwlimit.device.@m_aabbcc000002.up 3", concat(writes, "|"))
""")

    def test_invalid_input_writes_nothing_at_all(self):
        self.run_case(r"""
fixtures.hosts = {{MACAddress = "aa:bb:cc:00:00:01", FriendlyName = "Alpha", State = "1"},
                  {MACAddress = "aa:bb:cc:00:00:02", FriendlyName = "Beta", State = "1"}}
local rows = buildRows()
local changed, errors = saveDevices({down_aabbcc000001 = "10", up_aabbcc000001 = "",
                                     down_aabbcc000002 = "fast", up_aabbcc000002 = ""}, rows)
assert(not changed and #errors == 1 and #writes == 0, concat(writes, "|"))
assert(errors[1]:find("Beta", 1, true), errors[1])
changed, errors = saveDevices({down_aabbcc000001 = "10", up_aabbcc000001 = "99999"}, rows)
assert(not changed and #errors == 1 and #writes == 0)
""")

    def test_add_failure_is_reported_and_stops_writing_that_device(self):
        self.run_case(r"""
fixtures.hosts = {{MACAddress = "aa:bb:cc:00:00:01", FriendlyName = "Alpha", State = "1"}}
local rows = buildRows()
fail_add = true
local changed, errors = saveDevices({down_aabbcc000001 = "10", up_aabbcc000001 = ""}, rows)
assert(#errors == 1 and errors[1]:find("denied", 1, true))
assert(concat(writes, "|") == "add uci.bwlimit.device. m_aabbcc000001", concat(writes, "|"))
""")

    def test_html_escaping_and_mac_helpers(self):
        self.run_case(r"""
assert(esc([[<script>alert("x")&'y']]) == "&lt;script&gt;alert(&quot;x&quot;)&amp;&#39;y&#39;")
assert(macId("AA:BB:CC:DD:EE:FF") == "aabbccddeeff" and macId("aa-bb-cc-dd-ee-ff") == "aabbccddeeff")
assert(macId("aabbccddeeff") == "aabbccddeeff" and macId("aa:bb:cc") == nil and macId(nil) == nil)
assert(idToMac("aabbccddeeff") == "aa:bb:cc:dd:ee:ff")
""")


@unittest.skipUnless(LUA, 'Lua required')
class ModalRender(unittest.TestCase):
    """Run the whole modal with fake GUI modules: it must print the page and save correctly."""
    HARNESS = r"""
local opts = OPTS
local out, writes, pushed = {}, {}, {}
local applied = 0
local env = setmetatable({}, {__index = _G})
env.gettext = {textdomain = function() end}
env.T = function(v) return v end
env.ngx = {
  print = function(...) for i = 1, select('#', ...) do out[#out + 1] = tostring((select(i, ...))) end end,
  var = {request_method = opts.method},
  req = {get_post_args = function() return opts.args or {} end},
}
env.io = {open = function(path, mode)
  if path == "/etc/init.d/bwlimit" then return opts.available and {close = function() end} or nil end
  if path == "/tmp/bwlimit.status" then
    if not opts.status then return nil end
    local lines = {}
    for line in (opts.status .. "\n"):gmatch("(.-)\n") do lines[#lines + 1] = line end
    local i = 0
    return {lines = function() return function() i = i + 1 return lines[i] end end, close = function() end}
  end
end}
local modules = {
  datamodel = {
    get = function(path) if path == "uci.bwlimit.config." then return opts.available and {{value = ""}} or nil end end,
    add = function(path, name) writes[#writes + 1] = "add " .. name return name end,
    set = function(path, value) writes[#writes + 1] = "set " .. path .. " " .. value return true end,
    del = function(path) writes[#writes + 1] = "del " .. path return true end,
    apply = function() applied = applied + 1 end,
  },
  ["web.ui_helper"] = {
    createHeader = function(t) return "<HEADER " .. t .. ">" end,
    createMessages = function(m) local c = {} for _, x in ipairs(m or {}) do c[#c + 1] = x.content end return "<MSGS " .. table.concat(c, ";") .. ">" end,
    createSwitch = function(label, name, value) return "<SWITCH " .. name .. "=" .. tostring(value) .. ">" end,
    createLabel = function(label, text) return "<LABEL " .. tostring(text) .. ">" end,
    createFooter = function() return "<FOOTER>" end,
  },
  ["web.post_helper"] = {
    validateBoolean = function() return true end,
    handleQuery = function() return {enabled = "1", disable_fastcache = opts.fastcache}, {} end,
  },
  ["web.content_helper"] = {getMatchedContent = function(path)
    if path == "rpc.hosts.host." then return opts.hosts or {} end
    if path == "uci.bwlimit.device.@." then return opts.saved or {} end
  end},
  ["web.uimessage_helper"] = {
    pushMessage = function(text, level) pushed[#pushed + 1] = level .. ":" .. text end,
    popMessages = function() local m = {} for _, x in ipairs(pushed) do m[#m + 1] = {content = x, level = "error"} end return m end,
  },
  ["web.lp"] = {setpath = function() end, include = function() end},
}
env.require = function(name) return assert(modules[name], "unexpected module " .. name) end
local chunk = assert(loadfile(MODAL))
setfenv(chunk, env)
chunk()
local page = table.concat(out)
"""

    def run_modal(self, opts, checks):
        script = 'MODAL = %r\nOPTS = %s\n' % (str(MODAL), opts) + self.HARNESS + checks
        result = subprocess.run([LUA, '-'], input=script, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    HOSTS = r"""hosts = {
  {MACAddress = "aa:bb:cc:00:00:01", FriendlyName = "Alpha", IPAddress = "192.168.1.10", State = "1"},
  {MACAddress = "aa:bb:cc:00:00:02", FriendlyName = "<img src=x onerror=alert(1)>", IPAddress = "192.168.1.11", State = "1"},
}, saved = {
  {paramindex = "m_aabbcc000003", mac = "aa:bb:cc:00:00:03", name = "Tablet", down = "20", up = "5"},
}"""

    def test_unavailable_limiter_shows_a_message_and_nothing_else(self):
        self.run_modal('{available = false, method = "GET"}', r"""
assert(page:find("not installed", 1, true) and page:find("<FOOTER>", 1, true))
assert(not page:find("<table", 1, true) and #writes == 0)
""")

    def test_page_lists_devices_with_escaped_names_and_stored_limits(self):
        self.run_modal('{available = true, method = "GET", status = "state=active\\nmessage=limits applied on br-lan\\nrules=1", ' + self.HOSTS + '}', r"""
assert(page:find('name="down_aabbcc000001" value=""', 1, true))
assert(page:find('name="down_aabbcc000003" value="20"', 1, true) and page:find('name="up_aabbcc000003" value="5"', 1, true))
assert(page:find("Tablet (offline)", 1, true))
assert(page:find("&lt;img src=x onerror=alert(1)&gt;", 1, true) and not page:find("<img", 1, true))
assert(page:find("limits applied on br-lan (1 device(s) limited)", 1, true))
assert(page:find("<SWITCH enabled=1>", 1, true) and page:find("<SWITCH disable_fastcache=1>", 1, true))  -- on by default
assert(page:find('action="/modals/bwlimit-modal.lp"', 1, true))
assert(#writes == 0 and applied == 0)
""")

    def test_fast_cache_switch_shows_the_stored_value(self):
        self.run_modal('{available = true, method = "GET", fastcache = "0"}', r"""
assert(page:find("<SWITCH disable_fastcache=0>", 1, true))
assert(page:find("not applied yet", 1, true))
""")

    def test_saving_writes_the_limits_and_applies_once(self):
        self.run_modal('{available = true, method = "POST", args = {action = "SAVE", down_aabbcc000001 = "10", up_aabbcc000001 = "", '
                       'down_aabbcc000002 = "", up_aabbcc000002 = "", down_aabbcc000003 = "", up_aabbcc000003 = ""}, ' + self.HOSTS + '}', r"""
assert(applied == 1, applied)
local joined = table.concat(writes, "|")
assert(joined:find("add m_aabbcc000001", 1, true) and joined:find("@m_aabbcc000001.down 10", 1, true), joined)
assert(joined:find("del uci.bwlimit.device.@m_aabbcc000003.", 1, true), joined)  -- the Tablet limit was cleared
assert(#pushed == 0)
""")

    def test_invalid_input_shows_the_error_and_changes_nothing(self):
        self.run_modal('{available = true, method = "POST", args = {action = "SAVE", down_aabbcc000001 = "very fast", up_aabbcc000001 = ""}, ' + self.HOSTS + '}', r"""
assert(#writes == 0 and applied == 0)
assert(#pushed == 1 and pushed[1]:find("Alpha", 1, true), pushed[1] or "none")
assert(page:find("<MSGS error:Alpha", 1, true))
""")

    def test_post_without_save_does_not_touch_the_config(self):
        self.run_modal('{available = true, method = "POST", args = {action = "TABLE-REFRESH", down_aabbcc000001 = "10"}, ' + self.HOSTS + '}', r"""
assert(#writes == 0 and applied == 0)
""")


class Wiring(unittest.TestCase):
    def test_modal_is_registered_and_reachable_from_a_tab(self):
        registry = (ROOT / 'usr/share/transformer/scripts/unlock_and_refresh_web_config.lua').read_text()
        self.assertIn("{ name = 'bwlimitmodal', target = '/modals/bwlimit-modal.lp' }", registry)
        tabs = (ROOT / 'www/snippets/tabs-wanservices.lp').read_text()
        self.assertIn('{"bwlimit-modal.lp", T"Bandwidth Limiter"}', tabs)

    def test_commitapply_runs_the_engine_through_sh(self):
        ca = (ROOT / 'usr/share/transformer/commitapply/uci_bwlimit.ca').read_text().strip()
        self.assertEqual(ca, '^bwlimit /bin/sh /usr/share/transformer/scripts/bwlimit.sh apply')

    def test_mapping_exposes_config_and_devices(self):
        text = (ROOT / 'usr/share/transformer/mappings/uci/bwlimit.map').read_text()
        for option in ('enabled', 'disable_fastcache', 'lan_if', 'mac', 'name', 'down', 'up'):
            self.assertIn('"%s"' % option, text)
        self.assertIn('registerSimpleMap', text)
        self.assertIn('registerNamedMultiMap', text)
        self.assertIn('type = "device"', text)

    def test_scripts_are_valid_shell(self):
        for path in (ENGINE, ROOT / 'etc/init.d/bwlimit', ROOT / 'etc/hotplug.d/iface/97-bwlimit',
                     ROOT / 'etc/modgui_scripts/03_various.sh'):
            self.assertEqual(subprocess.run(['sh', '-n', str(path)]).returncode, 0, path)
        self.assertTrue(ENGINE.stat().st_mode & 0o111)
        self.assertTrue((ROOT / 'etc/init.d/bwlimit').stat().st_mode & 0o111)

    def test_init_script_applies_and_stops(self):
        text = (ROOT / 'etc/init.d/bwlimit').read_text()
        self.assertTrue(text.startswith('#!/bin/sh /etc/rc.common'))
        self.assertIn('START=100', text)  # after fcctlsettings (99), so Fast Cache is already set
        self.assertIn('bwlimit.sh apply', text)
        self.assertIn('bwlimit.sh stop', text)

    def test_hotplug_only_reacts_to_lan_ifup_when_enabled(self):
        text = (ROOT / 'etc/hotplug.d/iface/97-bwlimit').read_text()
        for case, expected in (({'ACTION': 'ifup', 'INTERFACE': 'lan'}, True), ({'ACTION': 'ifdown', 'INTERFACE': 'lan'}, False),
                               ({'ACTION': 'ifup', 'INTERFACE': 'wan'}, False)):
            for enabled in ('1', '0'):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp = Path(tmp)
                    log = tmp / 'log'
                    (tmp / 'uci').write_text('#!/bin/sh\necho %s\n' % enabled)
                    (tmp / 'uci').chmod(0o755)
                    script = text.replace('sh /usr/share/transformer/scripts/bwlimit.sh apply >/dev/null 2>&1 &',
                                          'echo applied >> "%s"' % log)
                    subprocess.run(['sh', '-c', script], env=dict(os.environ, PATH=str(tmp) + ':' + os.environ['PATH'], **case),
                                   timeout=10)
                    self.assertEqual(log.exists() and 'applied' in log.read_text(), expected and enabled == '1', (case, enabled))

    def test_setup_creates_defaults_once_and_enables_the_service(self):
        text = (ROOT / 'etc/modgui_scripts/03_various.sh').read_text()
        start = text.index('setup_bwlimit() {')
        function = text[start:text.index('\n}\n', start) + 3]
        self.assertGreater(text.index('\nsetup_bwlimit\n'), text.index('device_type='))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'rc.d').mkdir()
            log = tmp / 'log'
            fn = (function.replace('/etc/config/bwlimit', str(tmp / 'cfg')).replace('/etc/rc.d', str(tmp / 'rc.d'))
                  .replace('/etc/init.d/bwlimit enable', 'echo enable >> "%s"' % log)
                  .replace('chmod 755 /etc/init.d/bwlimit /usr/share/transformer/scripts/bwlimit.sh', 'echo chmod >> "%s"' % log))
            script = 'uci() { echo "uci $*" >> "%s"; }\n%s\nsetup_bwlimit\n' % (log, fn)
            self.assertEqual(subprocess.run(['sh', '-c', script], timeout=10).returncode, 0)
            first = log.read_text()
            for expected in ("uci set bwlimit.config=bwlimit", "uci set bwlimit.config.enabled=0",
                             "uci set bwlimit.config.disable_fastcache=1", "uci set bwlimit.config.lan_if=br-lan",
                             "uci commit bwlimit", "chmod", "enable"):
                self.assertIn(expected, first.replace("'", ''))
            # second run: configuration and service already there, nothing is reset
            (tmp / 'rc.d' / 'S100bwlimit').write_text('')
            log.write_text('')
            subprocess.run(['sh', '-c', script], timeout=10)
            self.assertNotIn('uci set', log.read_text())
            self.assertNotIn('enable', log.read_text())


if __name__ == '__main__':
    unittest.main()
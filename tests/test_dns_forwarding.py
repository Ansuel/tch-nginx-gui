"""Only simple per-domain DNS forwarding entries are editable."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
LUA = shutil.which("lua")


@unittest.skipUnless(LUA, "Lua interpreter required")
class DnsForwarding(unittest.TestCase):
    def test_round_trip_preserves_unrelated_dnsmasq_entries(self):
        modal = ROOT / "decompressed/gui_file/www/docroot/modals/ethernet-modal.lp"
        source = modal.read_text()
        helper = ROOT / "decompressed/gui_file/usr/share/transformer/scripts/interface-dns.lua"
        functions = ("local function run(...)\n" + helper.read_text() +
                     "\nend\nlocal readInterfaceDns = run()\n" +
                     source[source.index("local interfaceDns ="):
                            source.index("local dns_forward_tables")])
        setup = """
local output = {}
local print = function(line) table.insert(output, line) end
local curintf = 'lan'
local conn = {}
local peer = {'invalid','192.0.2.53','192.0.2.53','2001:db8::53'}
function conn:call(path, method)
    assert(path == 'network.interface' and method == 'dump')
    return {interface = {
        {interface='wan', up=true, ['dns-server']={'2001:db8::53'},
         inactive={['dns-server']=peer}},
        {interface='vpn_2', up=true, ['dns-server']={'2001:db8::53'}},
        {interface='down', up=false, ['dns-server']={'192.0.2.53'}},
    }}
end
function conn:close() self.closed = true end
local require = function(name)
    assert(name == 'ubus')
    return {connect = function() return conn end}
end
local T = function(value) return value end
local untaint = function(value) return value end
local post_helper = {
    validateStringIsDomainName = function(name)
        return not name:find('..', 1, true) or nil, 'Invalid domain'
    end,
    validateStringIsIP = function(ip)
        return ip == '192.0.2.53' or ip == '2001:db8::53' or nil, 'Invalid address'
    end,
}
"""
        checks = """
assert(conn.closed)
local rule = {value = '/example.org/wan'}
assert(dnsForwardFilter(rule, true) and rule.value == 'example.org wan')
assert(validateDnsForward(rule.value, rule, 'value', true))
assert(rule.value == '/example.org/wan')
assert(validateDnsForward('example.org vpn_2', {}, 'value', true))
for _, name in ipairs({'down', 'missing', 'wan#0', 'wan#3', 'vpn_2#2'}) do
    assert(not validateDnsForward('example.org ' .. name, {}, 'value', true))
end
run(rule.value)
assert(#output == 2 and output[1] == '/example.org/192.0.2.53' and output[2] == '/example.org/2001:db8::53')
peer = {'192.0.2.99'}
run(rule.value)
assert(output[3] == '/example.org/192.0.2.99')
run('/example.org/down')
assert(output[4] == '/example.org/')
for _, address in ipairs({'192.0.2.53', '2001:db8::53'}) do
    local entry = {}
    assert(validateDnsForward(' TelecomItalia.IT  ' .. address .. ' ', entry, 'value'))
    assert(entry.value == '/telecomitalia.it/' .. address)
    assert(dnsForwardFilter(entry))
    assert(entry.value == 'telecomitalia.it ' .. address)
end
for _, value in ipairs({'192.0.2.53', '/example.org/', '/a.example/b.example/192.0.2.53',
    '/example.org/192.0.2.53#5353', '/example.org/192.0.2.53@eth0'}) do
    local entry = {value = value}
    assert(not dnsForwardFilter(entry) and entry.value == value)
end
conn.call = function() error('unavailable') end
interfaceDns = readInterfaceDns()
assert(validateDnsForward('example.org 192.0.2.53', {}, 'value'))
assert(not validateDnsForward('example.org wan', {}, 'value', true))
for _, value in ipairs({'', '/domain/ 192.0.2.53', 'example..org 192.0.2.53',
    'example.org 192.0.2.53 extra', 'example.org 192.0.2.53#5353'}) do
    assert(not validateDnsForward(value, {}, 'value'))
end
"""
        result = subprocess.run(
            [LUA, "-"], input=setup + functions + checks, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)

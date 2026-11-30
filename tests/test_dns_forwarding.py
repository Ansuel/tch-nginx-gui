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
        functions = source[source.index("local function validateDnsForward"):
                           source.index("local dns_forward_tables")]
        setup = """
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
for _, value in ipairs({'', '/domain/ 192.0.2.53', 'example..org 192.0.2.53',
    'example.org 192.0.2.53 extra', 'example.org 192.0.2.53#5353'}) do
    assert(not validateDnsForward(value, {}, 'value'))
end
"""
        result = subprocess.run(
            [LUA, "-"], input=setup + functions + checks, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)

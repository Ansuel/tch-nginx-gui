"""Exercise LAN subnet validation with firmware-shaped interface data."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
LUAJIT = shutil.which("luajit")


@unittest.skipUnless(LUAJIT, "LuaJIT provides the router's bit module")
class LanSubnet(unittest.TestCase):
    def test_slash16_and_video_overlap(self):
        source = (ROOT / "decompressed/gui_file/www/docroot/modals/ethernet-modal.lp").read_text()
        validator = source[source.index("local function getInterfaceParameter"):
                           source.index("local function validateSFPIP")]
        setup = """
local bit = require("bit")
local format = string.format
local T = function(text) return text end
local function ipv42num(value)
    local a, b, c, d = value:match("^(%d+)%.(%d+)%.(%d+)%.(%d+)$")
    if a then return bit.tobit(a * 16777216 + b * 65536 + c * 256 + d) end
end
local aIPV = function(value) return ipv42num(value) ~= nil end
local vIP4N = function(value)
    return value == "255.255.0.0" or value == "255.255.255.0"
end
local isNonPublicIPRange = function(ip)
    return bit.band(ip, 0xffff0000) == bit.tobit(0xc0a80000)
end
local curintf = "lan"
local all_intfs = {{paramindex = "lan"}, {paramindex = "video", name = ""}}
local values = {
    ["uci.network.interface.@video.ipaddr"] = "192.168.10.1",
    ["uci.network.interface.@video.netmask"] = "255.255.255.0",
    ["uci.network.interface.@video.auto"] = "0",
    ["rpc.network.interface.@video.up"] = "0",
}
local proxy = {get = function(path)
    if values[path] ~= nil then return {{value = values[path]}} end
end}
"""
        checks = """
local mask16 = {localdevmask = "255.255.0.0"}
local mask24 = {localdevmask = "255.255.255.0"}
assert(validateGWIP("192.168.1.100", mask16))
values["rpc.network.interface.@video.up"] = "1"
local ok, err = validateGWIP("192.168.1.100", mask16)
assert(not ok and err:find("^%[netmask%].*video"))
ok, err = validateGWIP("192.168.10.100", mask24)
assert(not ok and err:find("^Gateway IP"))
assert(validateGWIP("192.168.1.100", mask24))
values["rpc.network.interface.@video.up"] = "0"
values["uci.network.interface.@video.auto"] = "1"
assert(not validateGWIP("192.168.1.100", mask16))
values["uci.network.interface.@video.netmask"] = nil
assert(validateGWIP("192.168.1.100", mask16))
assert(validateGWIP("192.168.1.100", {localdevmask = "255.0.255.0"}))
"""
        result = subprocess.run(
            [LUAJIT, "-"], input=setup + validator + checks, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)

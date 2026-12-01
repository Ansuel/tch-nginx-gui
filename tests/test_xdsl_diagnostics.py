"""Verify the diagnostic table with the two-direction counters in issue #843."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1] / "decompressed/gui_file"
LUA = shutil.which("lua")


@unittest.skipUnless(LUA, "Lua interpreter required")
class XdslDiagnostics(unittest.TestCase):
    def test_hlog_reuses_one_snapshot_for_all_bands(self):
        mapping = ROOT / "usr/share/transformer/mappings/rpc/xdslctl.map"
        script = r'''
local now, commands, mapping = 10, {}
local outputs = {
  show = "Mode: VDSL2\n",
  pbParams = "Medley Phase (Final) Band Plan\nUS: (0,1) (4,5)\nDS: (2,3) (6,7)\n",
  Hlog = string.rep("header\n", 8) ..
         "0 -12.3 dB\n1 -96.0 dB\n2 -25.0\n3 unavailable\n4 -45.0\n",
}
os.time = function() return now end
io.popen = function(command)
  local arg = assert(command:match("^xdslctl info %-%-(%w+)$"))
  commands[arg] = (commands[arg] or 0) + 1
  local file = assert(io.tmpfile())
  file:write(outputs[arg] or "")
  file:seek("set")
  return file
end
register = function(value) mapping = value end
package.preload.lasync = function() return {} end
dofile(PATH)
local function get(name) return mapping.get(mapping, name) end
assert(get("HlogScanBand") == "5")
assert(get("HlogUs1") == "-12.3,NaN,")
assert(get("HlogDs1") == tostring(tonumber("-25.0")) .. ",NaN,")
assert(get("UsBandNumber") == "2")
assert(commands.Hlog == 1 and commands.show == 1 and commands.pbParams == 1)

now = 20
outputs.Hlog = ""
outputs.pbParams = "Medley Phase (Final) Band Plan\n"
assert(get("HlogScanBand") == "0")
assert(get("UsBandNumber") == "0")
assert(commands.Hlog == 2 and commands.pbParams == 2)
'''
        result = subprocess.run(
            [LUA, "-"], input=f"PATH = {str(mapping)!r}\n" + script,
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_stats_use_the_requested_line_direction_and_interval(self):
        modal = (ROOT / "www/docroot/modals/diagnostics-xdsl-modal.lp").read_text()
        reader = modal[modal.index("local windows ="):modal.index("local function lineValue")]
        setup = """
local T = function(text) return text end
local unpack = table.unpack or unpack
local format = string.format
local post_helper = {secondsToTime = function(value) return value .. ' s' end}
local line0 = {
  UpstreamFECCurrentQuarter = '12', DownstreamFECCurrentQuarter = '45',
  UpstreamFECPreviousQuarter = '6', DownstreamFECPreviousQuarter = '644',
  UpstreamFECCurrentDay = '425', DownstreamFECCurrentDay = '1043646',
  UpstreamFECPreviousDay = '0', DownstreamFECPreviousDay = '0',
  UpstreamFECSinceSync = '18', DownstreamFECSinceSync = '45',
  CurrentQuarterElapsed = '644', PreviousQuarterElapsed = '900',
  CurrentDayElapsed = '15044', PreviousDayElapsed = '0', SinceSyncElapsed = '831',
}
local line1 = {DownstreamFECCurrentQuarter = '999', CurrentQuarterElapsed = '5'}
local proxy = {get = function(...)
  local reply = {}
  for _, path in ipairs({...}) do
    local line, param = path:match('@(line%d)%.(.+)')
    local values = line == 'line0' and line0 or line1
    if values[param] then reply[#reply + 1] = {param = param, value = values[param]} end
  end
  return reply
end}
"""
        checks = """
local headers, rows = readLineStats('line0')
assert(headers[3].header == 'Current 15-minute interval (644 s)')
assert(headers[6].header == 'Previous Day (0 s)')
assert(table.concat(rows[1], ',') == 'Upstream FEC,,12,6,425,0,18')
assert(table.concat(rows[2], ',') == 'Downstream FEC,,45,644,1043646,0,45')
local secondHeaders, secondRows = readLineStats('line1')
assert(secondHeaders[3].header == 'Current 15-minute interval (5 s)')
assert(secondRows[2][3] == '999' and secondRows[2][4] == '')
"""
        result = subprocess.run(
            [LUA, "-"], input=setup + reader + checks, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)

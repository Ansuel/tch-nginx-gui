"""Verify the diagnostic table with the two-direction counters in issue #843."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1] / "decompressed/gui_file"
LUA = shutil.which("lua")


@unittest.skipUnless(LUA, "Lua interpreter required")
class XdslDiagnostics(unittest.TestCase):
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

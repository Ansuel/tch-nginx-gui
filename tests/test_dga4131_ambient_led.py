"""Check that the DGA4131 ambient LED respects the saved switch during boot."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1] / "decompressed/ledfw_support-specificDGA4131"
LUA = shutil.which("lua")


@unittest.skipUnless(LUA, "Lua required")
class Dga4131AmbientLed(unittest.TestCase):
    def test_disabled_led_stays_off_when_the_wan_led_times_out(self):
        result = subprocess.run(
            [LUA, "-", str(ROOT)], text=True, capture_output=True, input=r'''
local configState, exportedColor = "0", nil
local events, timer
local cursor = {
  load = function() end,
  unload = function() end,
  commit = function() end,
  get = function(_, config, section, option)
    if section == "ambient" and option == "active" then return configState end
  end,
  set = function(_, config, section, option, value)
    if section == "ambient" and option == "color" then exportedColor = value end
  end,
}
package.preload.uci = function() return {cursor = function() return cursor end} end
package.preload.ubus = function()
  return {connect = function() return {listen = function(_, handlers) events = handlers end} end}
end
package.preload.uloop = function()
  return {
    init = function() end, run = function() end,
    timer = function(callback) timer = callback; return {} end,
  }
end
package.preload["tch.netlink"] = function() return {listen = function() return true end} end

local function action(_, value) return {value = value} end
staticLed, timerLed, runFunc, patternLed = action, action, action, action
assert(loadfile(arg[1] .. "/etc/ledfw/stateMachines.lua"))()
local override = patterns.ambient_status
local machine = stateMachines.ambient
local pattern, state = override.state, machine.initial
local function lit()
  for _, dependency in ipairs(machine.patterns_depend_on[state] or {}) do
    if dependency == "ambient_status" and pattern == "ambient_inactive" then
      return override.actions[pattern][1].value
    end
  end
  return machine.actions[state][1].value
end

local driver = assert(loadfile(arg[1] .. "/usr/lib/lua/ledframework/ubus.lua"))()
driver.start(function(event)
  pattern = override.transitions[pattern][event] or pattern
  state = machine.transitions[state][event] or state
end)

assert(lit() == false, "Saved off must override the startup animation")
events["ambient.status"]({state = "active"})
assert(lit() == false, "A service event must not override saved off")
events.xdsl({statuscode = 6})
events["network.interface"]({action = "ifup", interface = "wan"})
assert(timer)
timer()
assert(state == "ambient_on" and lit() == false and exportedColor == "off")

configState = "1"
events["ambient.status"]({state = "active"})
assert(lit() == true, "Re-enabling restores the current service pattern")
events["ambient.status"]({state = "inactive"})
assert(lit() == false, "Service-driven off still works with ambient enabled")
''',
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

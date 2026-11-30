"""Exercise the EasyMesh dashboard branch and its privileged preflight."""
from pathlib import Path
import shutil
import subprocess
import unittest

GUI = Path(__file__).resolve().parents[1] / "decompressed/gui_file"


@unittest.skipUnless(shutil.which("lua"), "Lua required")
class EasyMeshBoosterGui(unittest.TestCase):
    def run_lua(self, script, path):
        result = subprocess.run(
            ["lua", "-", str(GUI / path)], input=script, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_installed_agent_uses_native_card_and_respects_access(self):
        self.run_lua(r'''
T = function(value) return value end
gettext = {textdomain = function() end}
local installed, access, running, enabled, header, light
package.preload.easymesh_helper = function() return {
  is_supported = function() return false end,
  is_available = function() return installed end,
  booster_available = function() return installed end,
  booster_status = function() return {running=running, enabled=enabled} end,
} end
package.preload['web.ui_helper'] = function() return {
  createCardHeader = function(title, path, toggle)
    assert(title == 'EasyMesh' and path == '/modals/easy-mesh-configuration.lp' and not toggle)
    header = true
  end,
  createSimpleLight = function(state, label) light = {state, label}; return '' end,
} end
ngx = {print=function() end, ctx={session={hasAccess=function() return access end}}}
local function render()
  header, light = nil, nil
  assert(loadfile(arg[1]))()
end
installed=false; access=true; render(); assert(not header)
installed=true; access=false; render(); assert(not header)
access=true; running=false; enabled='0'; render()
assert(header and light[1]=='0' and light[2]=='Ethernet booster setup available')
running=true; enabled='1'; render(); assert(header and light[1]=='1')
running=false; render(); assert(header and light[2]=='Ethernet booster stopped')
''', "www/cards/020_wifiExtender.lp")

    def test_agent_save_checks_bridge_and_avoids_noop_restart(self):
        self.run_lua(r'''
local commands, commits, running, native, dhcp_ignore = {}, 0, true, false, '1'
local service, binary, package_name = 'easymesh-agent', 'easymesh-agent', 'easymesh_agent'
local config = {enabled='1', apply='1', controller='12:13:31:6f:52:6a', bridge='br-lan',
                uplink='eth3', ap_iface='wl0', channel='11', operating_class='81', tx_power='20'}
local cursor = {}
function cursor:get_all(pkg) assert(pkg==package_name); return config end
function cursor:get(pkg,_,key) assert(pkg==package_name); return config[key] end
function cursor:set(_,_,key,value) config[key]=value; return true end
function cursor:delete(_,_,key) config[key]=nil; return true end
function cursor:commit() commits=commits+1; return true end
function cursor:foreach(pkg,_,cb)
  if pkg=='network' then cb({['.name']='lan', type='bridge'})
  else cb({interface='lan', ignore=dhcp_ignore, ra='disabled', dhcpv6='disabled', ndp='disabled'}) end
end
package.preload.lfs = function() return {
  attributes=function(path)
    if path=='/usr/sbin/'..binary or path=='/etc/init.d/'..service
       or (native and path=='/usr/bin/multiap_agent') then return 'file' end
  end,
  symlinkattributes=function() return 'link' end,
} end
package.preload.uci = function() return {cursor=function() return cursor end} end
package.preload.ubus = function() return {connect=function() return {
  call=function(_,_,_,args)
    assert(args.name==service)
    return {[service]={instances={instance={running=running}}}}
  end,
  close=function() end,
} end} end
os.execute = function(command) commands[#commands+1]=command; return 0 end
local agent = assert(loadfile(arg[1]))()
local function input()
  local result={radio_iface=''}
  for k,v in pairs(config) do result[k]=v end
  return result
end
assert(agent.available() and agent.status().running)
assert(agent.save(input()))
assert(commits==0 and #commands==2)
dhcp_ignore='0'
assert(not agent.save(input()) and commits==0)
local bad=input(); bad.bridge='../bad'; assert(not agent.save(bad))
local off=input(); off.enabled='0'; assert(agent.save(off) and commits==1)
assert(commands[#commands]:find('disable'))
native=true
assert(not agent.available() and not agent.save(input()))
''', "usr/lib/lua/transformer/shared/easymesh_agent.lua")

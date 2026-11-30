"""Wireless modal regressions, based on AGTHF 1.3.6 radio values."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / 'decompressed/gui_file'
LUA = shutil.which('luajit') or shutil.which('lua')


@unittest.skipUnless(LUA, 'Lua required')
class WirelessModal(unittest.TestCase):
    def test_guest_security_clears_only_unused_wep_keys(self):
        mapping = GUI / 'usr/share/transformer/mappings/rpc/wireless.ap.security.map'
        result = subprocess.run([LUA, '-', str(mapping)], input=r'''
local security, deleted
local accessPoints = {
  ap2 = {ap_isolation = "1", wep_key = "stale"},
  ap3 = {ap_isolation = "1", wep_key = ""},
  ap4 = {ap_isolation = "1"},
  ap0 = {ap_isolation = "0", wep_key = "keep"},
}
local uci = {
  getall_from_uci = function(binding) return accessPoints[binding.sectionname] end,
  get_from_uci = function(binding) return "" end,
  set_on_uci = function(binding, value)
    if binding.config == "wireless" then
      accessPoints[binding.sectionname][binding.option] = value
    end
  end,
  delete_on_uci = function(binding)
    assert(binding.config == "wireless" and binding.option == "wep_key")
    accessPoints[binding.sectionname].wep_key = nil
    deleted = (deleted or 0) + 1
  end,
}
package.loaded.modgui = {getRightLoggerModule = function()
  return {new = function() return {} end}
end}
function mapper(name)
  if name == "ubus" then return {connect = function() return {} end} end
  assert(name == "ucihelper")
  return uci
end
register = function(mapping) security = mapping end
assert(loadfile(arg[1]))()

security.set(nil, "mode", "wep", "ap2")
assert(accessPoints.ap2.wep_key == "stale")
security.set(nil, "mode", "wpa2-psk", "ap2")
security.set(nil, "mode", "none", "ap3")
security.set(nil, "mode", "wpa3-psk", "ap4")
security.set(nil, "mode", "wpa2-psk", "ap0")
security.set(nil, "mode", "wpa2-psk", "ap2")
assert(deleted == 2 and accessPoints.ap2.wep_key == nil and accessPoints.ap3.wep_key == nil)
assert(accessPoints.ap2.security_mode == "wpa2-psk" and accessPoints.ap0.wep_key == "keep")
''', text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_power_bypass_rpc_is_blocked_only_on_dga4331(self):
        mapping = GUI / 'usr/share/transformer/mappings/rpc/wireless.radio.map'
        result = subprocess.run([LUA, '-', str(mapping)], input=r'''
local radio, model, written
register = function(mapping) radio = mapping end
function mapper(name)
    if name == "ubus" then return {connect = function() return {} end} end
    assert(name == "ucihelper")
    return {
        get_from_uci = function(binding)
            assert(binding.config == "env" and binding.option == "prod_friendly_name")
            return model
        end,
        set_on_uci = function(binding, value)
            assert(binding.sectionname == "radio_2G" and binding.option == "tx_power_overrule_reg")
            written = value
        end,
    }
end
package.loaded["transformer.shared.common.network"] = {}
package.loaded["transformer.shared.wifi"] = {}
assert(loadfile(arg[1]))()
model = "MediaAccess DGA4331"
local ok, err = radio.set(nil, "tx_power_overrule_reg", "1", "radio_2G")
assert(not ok and err and written == nil)
radio.set(nil, "tx_power_overrule_reg", "0", "radio_2G")
assert(written == "0")
for _, other in ipairs({"DGA4130", "MediaAccess DGA4131FWB", "MediaAccess TG788vn v2", ""}) do
    model = other
    radio.set(nil, "tx_power_overrule_reg", "1", "radio_2G")
    assert(written == "1")
    written = nil
end
''', text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def run_radio(self, assertions):
        modal = (GUI / 'www/docroot/modals/wireless-modal.lp').read_text()
        choices = modal[modal.index('local wifi_standard_24GHz ='):modal.index('local supported_modes_data')]
        validator = modal[modal.index('local function getValidateChannelWidth'):modal.index('local function getValidateExtraSpaces')]
        post = (GUI / 'usr/lib/lua/web/post_helper.lua').read_text()
        enum = post[post.index('function M.getValidateInEnumSelect('):post.index('\n---', post.index('function M.getValidateInEnumSelect('))]
        normalization = modal[modal.index('if native_channelwidth and content['):modal.index('\nif ngx.req.get_method()', modal.index('if native_channelwidth and content['))]
        script = r'''
local M, untaint_mt = {}, {}
local T = function(s) return s end
local untaint = function(s) return s end
local format, match, gsub = string.format, string.match, string.gsub
local tinsert = table.insert
local function listboxToText(options, value)
  for _, option in ipairs(options) do
    if option[1] == value then return option[2] end
  end
  return value
end
local variantSetting
package.preload.variant_helper = function()
  if variantSetting == nil then error('legacy firmware: no variant helper') end
  return {Wireless = {wireless = {channelWithNo160MHz = {value = variantSetting}}}}
end
''' + enum + r'''
local gVIES = M.getValidateInEnumSelect
local function radio(supported, band, width, quantenna, no160)
  variantSetting = no160
  package.loaded.variant_helper = nil
  local curradio, isIntRemman = 'radio_5G', quantenna and '1' or '0'
  local radioData = {[curradio] = {supported_standards = supported,
    supported_frequency_bands = band, requested_channel_width = width}}
  local content_helper = {getExactContent = function(t) t.standard = 'anac' end}
''' + choices + validator + r'''
  local function normalize(standard, width)
    local content = {standard = standard, requested_channel_width = width}
''' + normalization + r'''
    return content.requested_channel_width
  end
  return {standards = wifi_standard, widths = channelwidth, controls = cw,
    validate = getValidateChannelWidth, lists = cwmaps, normalize = normalize,
    powers = wifipower}
end
local function has(choices, value)
  for _, option in ipairs(choices) do
    -- The rendered options must have actual labels, rather than nil text.
    assert(type(option[2]) == 'string')
    string.format('<option value=%q>%s</option>', option[1], option[2])
    if option[1] == value then return true end
  end
  return false
end
''' + assertions
        result = subprocess.run([LUA, '-'], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_agthf_main_and_guest_have_ax_labels_and_native_widths(self):
        self.run_radio(r'''
local r = radio('anacax', '5GHz', '20/40/80', false, true)
assert(has(r.standards, 'anacax'))
assert(has(r.standards, 'anac'))
assert(has(r.widths, '20/40/80')) -- Guest label also calls listboxToText on this list.
assert(not has(r.widths, 'auto')) -- AGTHF disables 160 MHz in variant_helper.
assert(not has(r.widths, '20MHz'))
assert(r.controls.anacax == 'channelwidth160')
assert(r.normalize('anacax', '20/40/80MHz') == '20/40/80')
assert(r.normalize('anacax', 'auto') == '20/40/80')
assert(r.normalize('anac', 'auto') == '20/40/80')
assert(r.normalize('an', 'auto') == 'auto')
for _, standard in ipairs({'nac', 'nacax', 'acax'}) do
  assert(has(r.standards, standard) and r.controls[standard])
end
''')

    def test_width_validation_rejects_invalid_values_and_ignores_hidden_controls(self):
        self.run_radio(r'''
local r = radio('anacax', '5GHz', '20/40/80', false, true)
local data = {standard = 'anacax', requested_channel_width = '20/40/80'}
local validate = r.validate(r.widths)
assert(validate('20/40', data, 'channelwidth160'))
assert(data.requested_channel_width == '20/40')
assert(not validate('160', data, 'channelwidth160'))
assert(not validate('auto', data, 'channelwidth160'))
assert(data.requested_channel_width == '20/40')
assert(r.validate(r.lists.channelwidth40)('auto', data, 'channelwidth40'))
assert(data.requested_channel_width == '20/40')
local unrestricted = radio('anacax', '5GHz', '20/40/80', false, false)
assert(has(unrestricted.widths, 'auto'))
assert(unrestricted.validate(unrestricted.widths)('auto', data, 'channelwidth160'))
assert(data.requested_channel_width == 'auto')
assert(unrestricted.normalize('anac', '20/40/80MHz') == 'auto')
assert(unrestricted.normalize('anacax', '20/40/80MHz') == '20/40/80')
''')

    def test_wifi6_24ghz_and_legacy_radios_keep_their_own_choices(self):
        self.run_radio(r'''
local r = radio('bgnax', '2.4GHz', 'auto', false, true)
assert(has(r.standards, 'bgnax') and not has(r.standards, 'bg'))
assert(r.controls.bgnax == 'channelwidth40')
assert(has(r.widths, '20') and has(r.widths, 'auto'))
assert(not has(r.widths, '20/40/80'))
local old = radio('bgn', '2.4GHz', '20MHz', false)
assert(has(old.standards, 'bg') and not has(old.standards, 'bgnax'))
assert(has(old.standards, 'n') and old.controls.n == 'channelwidth40')
local legacy5g = radio('anac', '5GHz', '20/40MHz', false)
for _, standard in ipairs({'nac', 'ac'}) do
  assert(has(legacy5g.standards, standard))
  assert(legacy5g.controls[standard] == 'channelwidth80')
  local posted = {standard = standard, requested_channel_width = 'auto'}
  assert(legacy5g.validate(legacy5g.widths)('20/40MHz', posted, 'channelwidth80'))
  assert(posted.requested_channel_width == '20/40MHz')
end
assert(has(old.widths, '20MHz') and not has(old.widths, '20'))
local qtn = radio('anac', '5GHz', '20/40MHz', true)
assert(has(qtn.standards, 'anac') and not has(qtn.standards, 'an'))
assert(has(qtn.widths, '20/40MHz') and not has(qtn.widths, '20/40'))
local native = radio('anac', '5GHz', '20/40', false)
assert(has(native.widths, '20/40') and not has(native.widths, '20/40MHz'))
''')

    def test_modal_compiles(self):
        path = GUI / 'www/docroot/modals/wireless-modal.lp'
        result = subprocess.run([LUA, '-e', f'assert(loadfile({str(path)!r}))'],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_power_preserves_native_zero_and_legacy_signed_values(self):
        self.run_radio(r'''
local powers = radio('anacax', '5GHz', '20/40/80', false, true).powers
-- A missing current value makes the browser select -6 and saves it with
-- unrelated Wi-Fi edits. Native and legacy firmware both return "0".
assert(has(powers, '0'))
assert(not has(powers, '+0'))
assert(has(powers, '-6') and has(powers, '+1') and has(powers, '+2'))
local validate = gVIES(powers)
assert(validate('0') and validate('+2') and validate('-3'))
assert(powers[1][2] == '-6 dB')
''')

    def test_power_target_is_independent_of_offset_controls(self):
        modal = (GUI / 'www/docroot/modals/wireless-modal.lp').read_text()
        start = modal.index('local function formatTxPowerTarget(')
        power_format = modal[start:modal.index('ajax_helper.handleAjaxQuery(', start)]
        start = modal.index('local model = proxy.get("uci.env.var.prod_friendly_name")')
        power_controls = modal[start:modal.index('local allowed_channels = ', start)]
        self.run_radio(power_format + r'''
local validateTxPowerAdjust = gVIES(radio('bgn', '2.4GHz', '20MHz', false).powers)
local function power(param, isguest, stbLimit, isIntRemman, isExtRemman, model)
    local proxy = {get = function()
        return model and {{value = model}} or {}
    end}
''' + power_controls + r'''
    return maxTxPowerTarget, canAdjustTxPower
end
local broadcom = {max_target_power_adjusted = '16.50', tx_power_adjust = '+1'}
local quantenna = {max_target_power_adjusted = '21.0', tx_power_adjust = '0'}
local target, editable = power(broadcom, '0', false, '0', '0')
assert(target == '16.5 dBm' and editable)
target, editable = power(broadcom, '0', false, '0', '0', 'MediaAccess DGA4331')
assert(target == '16.5 dBm' and not editable)
target, editable = power(broadcom, '0', false, '0', '0', 'MediaAccess DGA4131FWB')
assert(target == '16.5 dBm' and editable)
target, editable = power(quantenna, '0', false, '1', '0')
assert(target == '21 dBm' and not editable)
target, editable = power({max_target_power_adjusted = '21.0'}, '0', false, '0', '0')
assert(target == '21 dBm' and not editable)
target, editable = power({tx_power_adjust = '0'}, '0', false, '0', '0')
assert(target == nil and editable)
assert(not select(2, power(broadcom, '1', false, '0', '0')))
assert(not select(2, power(broadcom, '0', true, '0', '0')))
assert(not select(2, power(broadcom, '0', false, '0', '1')))
''')


@unittest.skipUnless(LUA, 'Lua required')
class WirelessClientMonitor(unittest.TestCase):
    def test_ajax_clears_capabilities_when_monitored_client_disconnects(self):
        modal = GUI / 'www/docroot/modals/wireless-client-modal.lp'
        source = modal.read_text()
        ajax = source[source.index('local TIMERJS'):source.index('local args =')]
        script = r'''
local mac = '00:11:22:33:44:55'
local ap_path = 'rpc.wireless.ap.'
local station_path = ap_path .. '@ap0.station.'
local target = {paramindex = '@' .. mac, flags = 'active', rssi = '-45',
                capabilities = '802.11n', assoc_time = '60'}
local other = {paramindex = '@00:11:22:33:44:66', flags = 'active', rssi = '-50',
               capabilities = '802.11ac'}
local data = {[ap_path] = {{paramindex = '@ap0', ssid = 'wl0'}},
              [station_path] = {target, other}}
local ssid_reads = 0
local proxy = {get = function(path) return data[path] end}
local content_helper = {
  convertResultToObject = function(_, result) return result or {} end,
  getExactContent = function(content)
    ssid_reads = ssid_reads + 1
    assert(content.ssid == 'rpc.wireless.ssid.@wl0.ssid')
    content.ssid, content.radio = 'Test WiFi', 'radio_2G'
  end,
}
local match, format, floor = string.match, string.format, math.floor
local T = function(s) return s end
local ngx = {print = function(parts) print(table.concat(parts)) end}
''' + ajax + r'''
local requested = {untaint = function() return mac end}
AJAX(requested)
target.flags, target.rssi = '', '0'
AJAX(requested)
data[station_path] = {other}
AJAX(requested)
data[station_path] = {}
AJAX(requested)
target.flags, target.rssi, target.capabilities = 'active', '-42', '802.11ax'
data[station_path] = {target, other}
AJAX(requested)
assert(ssid_reads == 2)
'''
        result = subprocess.run([LUA, '-'], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        connected, stale, absent, empty, reconnected = map(json.loads, result.stdout.splitlines())
        self.assertEqual(connected['capabilities'], '802.11n')
        self.assertEqual(connected['ssid'], 'Test WiFi')
        self.assertEqual(connected['freq'], '2.4GHz')
        for response in (stale, absent, empty):
            self.assertEqual(response['capabilities'], '')
            self.assertEqual(response['ssid'], '')
            self.assertEqual(response['freq'], '')
            self.assertEqual(response['rssi'], '-100')
        self.assertEqual(reconnected['capabilities'], '802.11ax')


class ModalJavascript(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node required')
    def test_slider_and_failed_load_lifecycle(self):
        result = subprocess.run(['node', 'tests/test_modal_sliders.js'], cwd=ROOT,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()

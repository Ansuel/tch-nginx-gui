"""The mmpbx SIP extensions switch installs, removes and rolls back the plugin."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

APPLY = (Path(__file__).resolve().parents[1] / 'decompressed/gui_file'
         / 'usr/share/transformer/scripts/mmpbxSipdevApply.sh')

MMPBX = """mmpbx.sip_dev_0=device
mmpbx.sip_dev_1=device
mmpbx.fxs_dev_0=device
mmpbx.outgoing_map_sip_dev_0=outgoing_map
mmpbx.outgoing_map_sip_dev_0.device='sip_dev_0'
mmpbx.incoming_map_1=incoming_map
mmpbx.incoming_map_1.device='fxs_dev_0' 'sip_dev_0' 'sip_dev_1'
mmpbx.internal_map_1=internal_map
mmpbx.internal_map_1.device='sip_dev_1'
mmpbx.outgoing_map_fxs_dev_0=outgoing_map
mmpbx.outgoing_map_fxs_dev_0.device='fxs_dev_0'
"""

SYNC_MMPBX = """mmpbx.sip_profile_0=profile
mmpbx.fxs_dev_0=device
"""

PRELUDE = '''
uci() {
 echo "uci:$*" >&3
 case "$*" in
 *"get modgui.var.mmpbx_sipdev") echo "$SWITCH" ;;
 *"get mmpbx.state") head -n1 "$STATE_FILE"; [ "$(wc -l <"$STATE_FILE")" -le 1 ] || sed -i.bak 1d "$STATE_FILE" ;;
 esac
}
ubus() { echo "ubus:$*" >&3; [ "$HEALTH" = ok ]; }
logger() { echo "log:$*" >&3; }
uname() { case "$1" in -m) echo "$ARCH" ;; -r) echo "$KERNEL" ;; esac; }
sleep() { :; }
flock() { echo "flock:$*" >&3; [ -z "$FLOCK_FAIL" ]; }
# A restart publishes the next states; HEALTH_SEQ gives the ubus result of each restart in turn.
mmpbxd_service() {
 echo "mmpbxd:$*" >&3
 printf '%s\n' $RESTART_STATES >"$STATE_FILE"
 if [ "$CONCURRENT" = 1 ]; then printf concurrent >"$PBX_FILE"; fi
 set -- $HEALTH_SEQ
 if [ $# -gt 0 ]; then HEALTH=$1; shift; HEALTH_SEQ="$*"; fi
}
rm() { echo "rm:$*" >&3; command rm "$@"; }
mv() { echo "mv:$*" >&3; case "$*" in *"$FAIL_MV"*) [ -n "$FAIL_MV" ] && return 1 ;; esac; command mv "$@"; }
cp() { echo "cp:$*" >&3; case "$*" in *"$FAIL_CP"*) [ -n "$FAIL_CP" ] && return 1 ;; esac; command cp "$@"; }
exec 3>&1
'''


class MmpbxSipdevApply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for d in ('payload', 'lib/mmpbx', 'etc/config', 'rom/lib/mmpbx'):
            (self.root / d).mkdir(parents=True)
        (self.root / 'payload/libmmpbxrvsipdev.so').write_text('plugin')
        (self.root / 'payload/libcapn.so.1').write_text('capn')
        (self.root / 'payload/mmpbxrvsipdev.default').write_text('default')
        for lib in ('b2b', 'sips', 'sip'):
            (self.root / f'lib/librv_{lib}.so').write_text('rv')

    def run_script(self, action='state', **env):
        r = str(self.root)
        pbx = self.root / 'etc/config/mmpbx'
        pbx.write_text('custom maps')
        source = APPLY.read_text()
        for old, new in (('/usr/share/transformer/scripts/mmpbxSipdevRefs.lua', '"' + str(APPLY.with_name('mmpbxSipdevRefs.lua')) + '"'),
                         ('MMPBX_FILE=/etc/config/mmpbx', 'MMPBX_FILE=' + str(pbx)),
                         ('/usr/share/modgui/mmpbxrvsipdev', r + '/payload'),
                         ('/rom/usr/lib/mmpbx/libmmpbxrvsipdev.so', r + '/rom/lib/mmpbx/libmmpbxrvsipdev.so'),
                         ('/usr/lib/mmpbx/libmmpbxrvsipdev.so', r + '/lib/mmpbx/libmmpbxrvsipdev.so'),
                         ('/usr/lib/libcapn.so.1', r + '/lib/libcapn.so.1'),
                         ('/usr/lib/$lib.so', r + '/lib/$lib.so'),
                         ('/etc/config/mmpbxrvsipdev', r + '/etc/config/mmpbxrvsipdev'),
                         ('/etc/modgui-mmpbxrvsipdev.config', r + '/etc/saved.config'),
                         ('/etc/modgui-mmpbxrvsipdev.good', r + '/etc/good.config'),
                         ('/var/lock/mmpbx_sipdev.lock', r + '/lock'),
                         ('/etc/init.d/mmpbxd', 'mmpbxd_service')):
            self.assertIn(old, source)  # the longer rom path goes first
            source = source.replace(old, new)
        defaults = dict(LUA_INIT='@' + str(Path(__file__).with_name('mmpbx_sipdev_uci.lua').resolve()),
                        PBX_FILE=str(pbx), SWITCH='1', HEALTH='ok', ARCH='armv7l', KERNEL='4.1.52-rt', MMPBX=MMPBX, SIPDEV='', FAIL_MV='', FAIL_CP='', FLOCK_FAIL='',
                        RESTART_STATES='STOPPING RUNNING', HEALTH_SEQ='', STATE_FILE=r + '/state')
        Path(defaults['STATE_FILE']).write_text('RUNNING\n')  # stale state before the restart
        defaults.update(env)
        result = subprocess.run(['sh', '-c', PRELUDE + 'set -- ' + action + '\n' + source],
                                env=dict(os.environ, **defaults),
                                capture_output=True, text=True, timeout=10)
        return result, result.stdout.splitlines()

    def assert_untouched(self, result, calls):
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse([c for c in calls if c.startswith(('cp:', 'mmpbxd:', 'rm:', 'mv:'))])
        self.assertIn('uci:set modgui.var.mmpbx_sipdev=0', calls)
        self.assertFalse((self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').exists())

    def test_enable_installs_and_restarts_once(self):
        result, calls = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').read_text(), 'plugin')
        self.assertEqual((self.root / 'lib/libcapn.so.1').read_text(), 'capn')
        self.assertEqual((self.root / 'etc/config/mmpbxrvsipdev').read_text(), 'default')
        self.assertEqual(calls.count('mmpbxd:restart'), 1)
        self.assertNotIn('uci:set modgui.var.mmpbx_sipdev=0', calls)

    def test_enable_restores_saved_config(self):
        (self.root / 'etc/saved.config').write_text('saved')
        result, _ = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'etc/config/mmpbxrvsipdev').read_text(), 'saved')

    def test_enable_writes_references_for_restored_devices(self):
        (self.root / 'etc/saved.config').write_text('saved')
        result, calls = self.run_script(MMPBX=SYNC_MMPBX,
                                        SIPDEV='mmpbxrvsipdev.sip_dev_0=device\nmmpbxrvsipdev.sip_dev_1=device\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        for dev in ('sip_dev_0', 'sip_dev_1'):
            for c in (f'uci:set mmpbx.{dev}=device', f'uci:set mmpbx.outgoing_map_{dev}.device={dev}',
                      f'uci:list mmpbx.outgoing_map_{dev}.profile=sip_profile_0'):
                self.assertIn(c, calls)
        self.assertLess(calls.index('uci:commit mmpbx'), calls.index('mmpbxd:restart'))
        self.assertEqual(calls.count('mmpbxd:restart'), 1)

    def test_actions_take_the_lock_before_any_work(self):
        for action, extra in (('state', {}), ('sync', dict(MMPBX=SYNC_MMPBX))):
            with self.subTest(action=action):
                result, calls = self.run_script(action, **extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls[0], 'flock:9')
                self.assertEqual(calls.count('flock:9'), 1)

    def test_failed_lock_stops_without_touching_anything(self):
        for action in ('state', 'sync'):
            with self.subTest(action=action):
                result, calls = self.run_script(action, FLOCK_FAIL='1')
                self.assertEqual(result.returncode, 1)
                self.assertTrue([c for c in calls if c.startswith('log:') and 'lock' in c], calls)
                self.assertFalse([c for c in calls if c.startswith(('uci:', 'cp:', 'mmpbxd:', 'rm:', 'mv:'))
                                  and 'get modgui.var' not in c], calls)

    def test_usage_error_takes_no_lock(self):
        result, calls = self.run_script('bogus')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('flock:9', calls)

    def good(self):
        return self.root / 'etc/good.config'

    def test_enable_success_keeps_good_config_private(self):
        result, _ = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.good().read_text(), 'default')
        self.assertEqual(self.good().stat().st_mode & 0o777, 0o600)

    def test_failed_enable_keeps_no_good_config(self):
        self.run_script(HEALTH='fail')
        self.assertFalse(self.good().exists())

    def test_health_ignores_stale_running(self):
        result, calls = self.run_script(RESTART_STATES='RUNNING RUNNING STOPPING STARTING RUNNING')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.count('uci:-P /var/state -q get mmpbx.state'), 5)

    def test_health_fails_when_state_never_leaves_running(self):
        result, calls = self.run_script(RESTART_STATES='RUNNING')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('log:-t mmpbx_sipdev rolled back: plugin did not register', calls)

    def test_health_fails_when_running_never_returns(self):
        result, calls = self.run_script(RESTART_STATES='STOPPING STARTING')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls.count('mmpbxd:restart'), 2)
        self.assertNotIn('ubus:list mmpbxrvsipdev.registrar', calls[:calls.index('mmpbxd:restart') + 1])

    def test_enable_refuses_unsupported_platform(self):
        for env in (dict(KERNEL='4.1.38'), dict(ARCH='mips')):
            with self.subTest(env=env):
                result, calls = self.run_script(**env)
                self.assert_untouched(result, calls)

    def test_enable_refuses_foreign_libcapn_and_stock_plugin(self):
        (self.root / 'lib/libcapn.so.1').write_text('other')
        result, calls = self.run_script()
        self.assert_untouched(result, calls)
        self.assertEqual((self.root / 'lib/libcapn.so.1').read_text(), 'other')
        (self.root / 'lib/libcapn.so.1').unlink()
        (self.root / 'rom/lib/mmpbx/libmmpbxrvsipdev.so').write_text('stock')
        result, calls = self.run_script()
        self.assert_untouched(result, calls)

    def test_failed_health_check_rolls_back(self):
        result, calls = self.run_script(HEALTH='fail')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls.count('mmpbxd:restart'), 2)
        self.assertFalse((self.root / 'etc/config/mmpbxrvsipdev').exists())
        self.assertFalse((self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').exists())
        self.assertIn('uci:-q delete mmpbx.sip_dev_0', calls)
        self.assertIn('uci:set modgui.var.mmpbx_sipdev=0', calls)

    def test_disable_removes_config_before_restart(self):
        (self.root / 'etc/config/mmpbxrvsipdev').write_text('conf')
        (self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').write_text('plugin')
        (self.root / 'lib/libcapn.so.1').write_text('capn')
        result, calls = self.run_script(SWITCH='0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.count('mmpbxd:restart'), 1)
        restart = calls.index('mmpbxd:restart')
        move = next(i for i, c in enumerate(calls) if c.startswith('mv:'))
        plugin_rm = next(i for i, c in enumerate(calls)
                         if c.startswith('rm:') and 'libmmpbxrvsipdev.so' in c)
        self.assertLess(move, plugin_rm)
        self.assertLess(plugin_rm, restart)
        self.assertLess(calls.index('uci:-q delete mmpbx.sip_dev_1'), restart)
        self.assertTrue((self.root / 'etc/saved.config').exists())
        self.assertFalse((self.root / 'lib/libcapn.so.1').exists())

    def test_disable_with_failing_move_keeps_plugin_and_does_not_restart(self):
        (self.root / 'etc/config/mmpbxrvsipdev').write_text('conf')
        (self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').write_text('plugin')
        result, calls = self.run_script(SWITCH='0', FAIL_MV='saved.config')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('mmpbxd:restart', calls)
        self.assertTrue((self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').exists())
        self.assertFalse([c for c in calls if c.startswith('rm:')])

    def test_enable_with_failing_copy_leaves_no_config_and_no_restart(self):
        result, calls = self.run_script(FAIL_CP='libmmpbxrvsipdev.so')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('mmpbxd:restart', calls)
        self.assertFalse((self.root / 'etc/config/mmpbxrvsipdev').exists())
        self.assertFalse((self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').exists())
        self.assertFalse(list((self.root / 'lib/mmpbx').glob('*.new')))
        self.assertIn('uci:set modgui.var.mmpbx_sipdev=0', calls)

    def test_plugin_is_copied_through_temporary_name(self):
        _, calls = self.run_script()
        self.assertTrue(any(c.startswith('mv:') and c.split()[-2].endswith('libmmpbxrvsipdev.so.new')
                            for c in calls))

    def test_disable_keeps_foreign_libcapn(self):
        (self.root / 'etc/config/mmpbxrvsipdev').write_text('conf')
        (self.root / 'lib/libcapn.so.1').write_text('other')
        result, _ = self.run_script(SWITCH='0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'lib/libcapn.so.1').read_text(), 'other')

    def test_disable_when_not_installed_does_nothing(self):
        result, calls = self.run_script(SWITCH='0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('mmpbxd:restart', calls)

    def test_remove_refs_keeps_other_devices_and_list_entries(self):
        (self.root / 'etc/config/mmpbxrvsipdev').write_text('conf')
        _, calls = self.run_script(SWITCH='0')
        deleted = {c.split()[-1] for c in calls if c.startswith('uci:-q delete')}
        self.assertEqual(deleted, {'mmpbx.sip_dev_0', 'mmpbx.sip_dev_1',
                                   'mmpbx.outgoing_map_sip_dev_0', 'mmpbx.internal_map_1'})
        self.assertIn('uci:list mmpbx.incoming_map_1.device=fxs_dev_0', calls)
        self.assertNotIn('uci:-q delete mmpbx.incoming_map_1', calls)
        self.assertNotIn('uci:-q delete mmpbx.fxs_dev_0', calls)

    def test_sync_adds_device_and_default_outgoing_map(self):
        result, calls = self.run_script('sync', MMPBX=SYNC_MMPBX, SIPDEV='mmpbxrvsipdev.sip_dev_2=device\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        for c in ('uci:set mmpbx.sip_dev_2=device', 'uci:set mmpbx.sip_dev_2.config=mmpbxrvsipdev',
                  'uci:set mmpbx.outgoing_map_sip_dev_2=outgoing_map',
                  'uci:set mmpbx.outgoing_map_sip_dev_2.device=sip_dev_2',
                  'uci:list mmpbx.outgoing_map_sip_dev_2.profile=sip_profile_0',
                  'uci:list mmpbx.outgoing_map_sip_dev_2.priority=1'):
            self.assertIn(c, calls)
        self.assertLess(calls.index('uci:commit mmpbx'), calls.index('mmpbxd:restart'))
        self.assertEqual(calls.count('mmpbxd:restart'), 1)

    def test_sync_keeps_existing_outgoing_map(self):
        mmpbx = SYNC_MMPBX + "mmpbx.my_map=outgoing_map\nmmpbx.my_map.device='sip_dev_2'\n"
        _, calls = self.run_script('sync', MMPBX=mmpbx, SIPDEV='mmpbxrvsipdev.sip_dev_2=device\n')
        self.assertFalse([c for c in calls if 'outgoing_map_sip_dev_2' in c])

    def test_sync_without_sip_profile_creates_no_outgoing_map(self):
        mmpbx = "mmpbx.fxs_dev_0=device\n"
        result, calls = self.run_script('sync', MMPBX=mmpbx, SIPDEV='mmpbxrvsipdev.sip_dev_2=device\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('uci:set mmpbx.sip_dev_2=device', calls)
        self.assertFalse([c for c in calls if 'outgoing_map' in c])
        self.assertTrue([c for c in calls if c.startswith('log:')])

    def test_sync_preserves_multiple_existing_devices_and_maps(self):
        for count in (2, 10):
            with self.subTest(count=count):
                devices = ''.join(f'mmpbxrvsipdev.sip_dev_{i}=device\n' for i in range(count))
                result, calls = self.run_script('sync', SIPDEV=devices)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse([c for c in calls if 'delete' in c or '_map_' in c], calls)

    def test_failed_read_does_not_remove_devices(self):
        result, calls = self.run_script('sync', FAIL_READ='mmpbxrvsipdev')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('uci:commit mmpbx', calls)
        self.assertNotIn('mmpbxd:restart', calls)

    def test_failed_sync_restores_custom_maps_before_retry(self):
        result, calls = self.sync_with_good('good', HEALTH_SEQ='fail ok', SIMULATE_EDIT='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([c for c in calls if c.startswith('before:')], ['before:custom maps'] * 2)

    def test_failed_sync_keeps_concurrent_mapping_save(self):
        result, calls = self.sync_with_good('good', HEALTH_SEQ='fail ok', SIMULATE_EDIT='1', CONCURRENT='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([c for c in calls if c.startswith('before:')], ['before:custom maps', 'before:concurrent'])

    def test_snapshot_failure_stops_before_changing_maps(self):
        result, calls = self.run_script('sync', FAIL_CP='mmpbx-sipdev.')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('uci:commit mmpbx', calls)
        self.assertNotIn('mmpbxd:restart', calls)

    def test_sync_removes_references_of_deleted_device(self):
        result, calls = self.run_script('sync', SIPDEV='mmpbxrvsipdev.sip_dev_0=device\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        deleted = {c.split()[-1] for c in calls if c.startswith('uci:-q delete')}
        self.assertEqual(deleted, {'mmpbx.sip_dev_1', 'mmpbx.internal_map_1'})
        self.assertIn('uci:list mmpbx.incoming_map_1.device=fxs_dev_0 sip_dev_0', calls)
        restart = calls.index('mmpbxd:restart')
        self.assertLess(calls.index('uci:-q delete mmpbx.sip_dev_1'), restart)
        self.assertLess(calls.index('uci:commit mmpbx'), restart)

    def test_sync_refreshes_stale_plugin(self):
        (self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').write_text('old')
        result, calls = self.run_script('sync', MMPBX=SYNC_MMPBX)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').read_text(), 'plugin')
        self.assertLess(next(i for i, c in enumerate(calls) if c.startswith('cp:')), calls.index('mmpbxd:restart'))

    def test_sync_with_failing_refresh_does_not_restart(self):
        (self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').write_text('old')
        result, calls = self.run_script('sync', MMPBX=SYNC_MMPBX, FAIL_CP='libmmpbxrvsipdev.so')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('mmpbxd:restart', calls)

    def test_sync_leaves_current_plugin_alone(self):
        (self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').write_text('plugin')
        _, calls = self.run_script('sync', MMPBX=SYNC_MMPBX)
        self.assertFalse([c for c in calls if c.startswith('cp:') and 'libmmpbxrvsipdev.so' in c])

    def sync_with_good(self, good, conf='bad', **env):
        (self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').write_text('plugin')
        (self.root / 'etc/config/mmpbxrvsipdev').write_text(conf)
        if good is not None:
            self.good().write_text(good)
        return self.run_script('sync', MMPBX=SYNC_MMPBX, **env)

    def test_sync_success_writes_good_config(self):
        result, calls = self.sync_with_good(None, conf='new')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.good().read_text(), 'new')
        self.assertEqual(self.good().stat().st_mode & 0o777, 0o600)
        self.assertIn('log:-t mmpbx_sipdev synced', calls)

    def test_sync_failure_restores_last_good_config(self):
        result, calls = self.sync_with_good('good', HEALTH_SEQ='fail ok',
                                            SIPDEV='mmpbxrvsipdev.sip_dev_0=device\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'etc/config/mmpbxrvsipdev').read_text(), 'good')
        self.assertEqual(self.good().read_text(), 'good')
        self.assertEqual(calls.count('mmpbxd:restart'), 2)
        self.assertEqual(calls.count('uci:commit mmpbx'), 2)  # refs follow the restored devices
        self.assertIn('log:-t mmpbx_sipdev sync failed, restored last good config', calls)
        self.assertNotIn('uci:set modgui.var.mmpbx_sipdev=0', calls)

    def test_sync_failure_without_good_config_rolls_back(self):
        result, calls = self.sync_with_good(None, HEALTH='fail')
        self.assertEqual(result.returncode, 1)
        self.assert_rolled_back(calls)

    def test_sync_failure_with_unchanged_good_config_rolls_back(self):
        result, calls = self.sync_with_good('bad', HEALTH='fail')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(calls.count('mmpbxd:restart'), 2)
        self.assert_rolled_back(calls)

    def test_sync_second_failure_rolls_back(self):
        result, calls = self.sync_with_good('good', HEALTH='fail')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(calls.count('mmpbxd:restart'), 3)
        self.assert_rolled_back(calls)

    def assert_rolled_back(self, calls):
        self.assertFalse((self.root / 'etc/config/mmpbxrvsipdev').exists())
        self.assertFalse((self.root / 'lib/mmpbx/libmmpbxrvsipdev.so').exists())
        self.assertIn('uci:set modgui.var.mmpbx_sipdev=0', calls)
        self.assertIn('log:-t mmpbx_sipdev rolled back: plugin did not register', calls)

    def test_sync_noop_when_disabled(self):
        result, calls = self.run_script('sync', SWITCH='0', SIPDEV='mmpbxrvsipdev.sip_dev_2=device\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse([c for c in calls if not c.startswith(('uci:-q get', 'flock'))])

class CommitApplyRuleTest(unittest.TestCase):

    SCRIPT = '/usr/share/transformer/scripts/mmpbxSipdevApply.sh'
    CA = APPLY.parents[1] / 'commitapply'

    def rule(self, name, tail):
        return next(l for l in (self.CA / name).read_text().splitlines()
                    if l.endswith(f'-- {tail}')).split(' ', 1)

    def test_rules_start_the_actions_detached(self):
        # lasync kills the process group after 30 s; a detached script survives that
        detached = f'start-stop-daemon -S -b -x {self.SCRIPT} -- '
        self.assertEqual(self.rule('uci_modgui.ca', 'state')[1], detached + 'state')
        self.assertEqual(self.rule('uci_mmpbx.ca', 'sync'), [r'^mmpbxrvsipdev%.', detached + 'sync'])

    def test_rule_matches_path_reported_by_transformer(self):
        # transformer reports config.type.section.option, so the type is part of the path
        pattern, _ = self.rule('uci_modgui.ca', 'state')
        code = ('print(("modgui.var.var.mmpbx_sipdev"):match(arg[1]) ~= nil, '
                '("modgui.var.var.mmpbx_sipdev_x"):match(arg[1]) ~= nil)')
        result = subprocess.run(['lua', '-', pattern], input=code, text=True, capture_output=True)
        self.assertEqual(result.stdout.split(), ['true', 'false'], result.stderr)


if __name__ == '__main__':
    unittest.main()

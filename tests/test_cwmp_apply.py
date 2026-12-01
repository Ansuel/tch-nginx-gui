"""Verify CWMP GUI apply stops disabled services and can re-enable them."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'decompressed/gui_file'
SCRIPT = ROOT / 'usr/share/transformer/scripts/ispConfigHelper.sh'
NETWORK = ROOT / 'etc/modgui_scripts/06_network.sh'


class CwmpApply(unittest.TestCase):
    def apply(self, state, running=False, fail='', pid_running=False, command=('cwmp',)):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            actions = base / 'actions'
            uci = base / 'uci'
            uci.write_text('''#!/bin/sh
case "$*" in
  '-q get cwmpd.cwmpd_config.state') printf '%s' "$STATE" ;;
  'get cwmpd.cwmpd_config.acs_url'|'get -q cwmpd.cwmpd_config.acs_url')
    printf '%s' 'https://old.example/acs' ;;
  'get -q cwmpd.cwmpd_config.interface') printf 'wan' ;;
  'get -q dhcp.dnsmasq.server') printf '192.0.2.53' ;;
  'set '*|'commit'*) exit 0 ;;
  *) exit 1 ;;
esac
''')
            uci.chmod(0o755)
            curl = base / 'curl'
            curl.write_text('''#!/bin/sh
[ "$3" = 'https://fwa.cdp.tim.it/cwmpdWeb/CPEMgt' ] && printf 'ok'
''')
            curl.chmod(0o755)
            pidof = base / 'pidof'
            pidof.write_text('#!/bin/sh\n[ "$PID_RUNNING" = 1 ]\n')
            pidof.chmod(0o755)
            service = base / 'cwmpd'
            service.write_text('''#!/bin/sh
echo "$1" >> "$ACTIONS"
[ "$1" = "$FAIL" ] && exit 1
if [ "$1" = running ]; then
  [ "$RUNNING" = 1 ]
else
  exit 0
fi
''')
            service.chmod(0o755)
            source = SCRIPT.read_text().replace('/etc/init.d', str(base))
            source = source.replace('/etc/cwmpd.db', str(base / 'cwmpd.db'))
            result = subprocess.run(
                ['sh', '-s', '--', *command], input=source, text=True, capture_output=True,
                env=dict(os.environ, PATH=f'{base}:{os.environ["PATH"]}',
                         debug='0', STATE=state, RUNNING=str(int(running)),
                         ACTIONS=str(actions), FAIL=fail, PID_RUNNING=str(int(pid_running))),
            )
            return result, actions.read_text().splitlines() if actions.exists() else []

    def test_disable_stops_and_removes_boot_enablement(self):
        for running in (True, False):
            with self.subTest(running=running):
                result, actions = self.apply('0', running)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(actions, ['disable', 'stop'])

    def test_enable_starts_previously_stopped_daemon(self):
        result, actions = self.apply('1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(actions, ['enable', 'running', 'start'])

    def test_configuration_edits_reload_running_daemon(self):
        result, actions = self.apply('1', running=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(actions, ['enable', 'running', 'reload'])

    def test_invalid_or_missing_state_does_not_start_cwmp(self):
        for state in ('', '2', 'garbage'):
            with self.subTest(state=state):
                result, actions = self.apply(state)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(actions, [])

    def test_legacy_init_without_running_command_reloads_existing_process(self):
        result, actions = self.apply('1', pid_running=True, fail='running')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(actions, ['enable', 'reload'])

    def test_service_errors_are_reported(self):
        for state, action in [('0', 'disable'), ('0', 'stop'),
                              ('1', 'enable'), ('1', 'start'), ('1', 'reload')]:
            with self.subTest(action=action):
                result, actions = self.apply(state, running=action == 'reload', fail=action)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(actions[-1], action)

    def test_transformer_apply_uses_state_aware_helper(self):
        rule = ROOT / 'usr/share/transformer/commitapply/uci_cwmpd.ca'
        self.assertEqual(rule.read_text().strip(),
                         '^cwmpd /usr/share/transformer/scripts/ispConfigHelper.sh cwmp')

    def test_isp_setup_respects_cwmp_state_when_acs_changes(self):
        for isp in ('TIM', 'Fastweb'):
            for state, expected in [('0', ['disable', 'stop']),
                                    ('1', ['enable', 'running', 'restart'])]:
                with self.subTest(isp=isp, state=state):
                    result, actions = self.apply(state, running=True, command=('setup', isp))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(actions, expected)

    def test_installer_guards_native_and_legacy_boot_paths(self):
        source = NETWORK.read_text()
        install = source[source.index('install_cwmp_start_guard()'):source.index('check_isp_config()')]
        fixtures = {
            'cwmpd': 'start_service() {\n  procd_open_service cwmpd\n}\nstart_service\n',
            'cwmpdboot': 'boot() {\n  wait_for_voice_up\n  procd_open_service cwmpd\n}\nboot\n',
        }
        with tempfile.TemporaryDirectory() as directory:
            init_dir = Path(directory)
            for name, body in fixtures.items():
                script = init_dir / name
                script.write_text('''#!/bin/sh
uci() { printf '%s' "$STATE"; }
wait_for_voice_up() { :; }
procd_open_service() { echo registered; }
''' + body)
                script.chmod(0o755)

            for _ in range(2):
                result = subprocess.run(['sh', '-s', '--', init_dir],
                                        input=install + 'patch_cwmp_init_scripts "$1"\n',
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, '')

            for name in fixtures:
                with self.subTest(script=name):
                    script = init_dir / name
                    self.assertEqual(script.read_text().count('cwmpd.cwmpd_config.state'), 1)
                    self.assertEqual(script.stat().st_mode & 0o777, 0o755)
                    for state, expected in [('0', ''), ('1', 'registered'), ('', 'registered')]:
                        result = subprocess.run([script], env=dict(os.environ, STATE=state),
                                                text=True, capture_output=True)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.strip(), expected)


if __name__ == '__main__':
    unittest.main()

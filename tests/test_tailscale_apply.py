"""Disabling must terminate Tailscale even with unusable connection settings."""
import os
from pathlib import Path
import subprocess
import unittest

APPLY = (Path(__file__).resolve().parents[1] / 'decompressed/gui_file'
         / 'usr/share/transformer/scripts/tailscaleApply.sh')


class TailscaleApply(unittest.TestCase):
    def test_exit_node_return_route(self):
        source = APPLY.read_text().split('# Disabling must work')[0]
        source = source.replace('/etc/init.d/network', 'true').replace('/etc/init.d/firewall', 'true')
        for connect, exit_node in [('1', '1'), ('1', '0'), ('0', '1')]:
            with self.subTest(connect=connect, exit_node=exit_node):
                script = 'uci() { echo "$*"; }\n' + source + f"""
connect={connect}
advertise_exit_node={exit_node}
configure_network
"""
                lines = subprocess.check_output(['sh', '-c', script], text=True).splitlines()
                route = 'network.modgui_tailscale_return'
                self.assertIn(f'-q delete {route}', lines)
                settings = [line for line in lines if line.startswith(f'set {route}')]
                if connect == exit_node == '1':
                    self.assertEqual(settings, [
                        f'set {route}=route', f'set {route}.interface=modgui_tailscale',
                        f'set {route}.target=100.64.0.0', f'set {route}.netmask=255.192.0.0',
                        f'set {route}.metric=1024'])
                else:
                    self.assertEqual(settings, [])

    def test_disable_ignores_invalid_settings_and_funnel_failures(self):
        source = APPLY.read_text().replace('/usr/share/modgui-tailscale/tailscale.connect', 'worker')
        source = source.replace('/etc/init.d/tailscale', 'service')
        source = source.replace('/etc/init.d/network', 'network_service')
        source = source.replace('/etc/init.d/firewall', 'firewall_service')
        prelude = '''
uci() {
 case "$*" in
 *service.enabled) echo "$ENABLED" ;;
 *service.hostname) echo invalid/hostname ;;
 *service.port|*service.funnel_port|*service.funnel_ssh_port) echo invalid ;;
 *service.funnel_enabled|*service.funnel_ssh_enabled) echo 1 ;;
 *) echo "uci:$*" ;;
 esac
}
worker() { echo "worker:$*"; return "$FAIL_WORKER"; }
service() { echo "service:$*" >&3; }
network_service() { echo NETWORK_REMOVED >&3; }
firewall_service() { echo FIREWALL_REMOVED >&3; }
rm() { :; }
exec 3>&1
'''
        for enabled in ('0', '1'):
            for fail in ('0', '1'):
                with self.subTest(enabled=enabled, fail=fail):
                    result = subprocess.run(['sh', '-c', prelude + source],
                                            env=dict(os.environ, ENABLED=enabled, FAIL_WORKER=fail),
                                            capture_output=True, text=True, timeout=5)
                    if enabled == '0':
                        self.assertEqual(result.returncode, 0, result.stderr)
                        for action in ('uci:-q delete network.modgui_tailscale_return', 'worker:funnel-stop', 'worker:funnel-ssh-stop',
                                       'service:stop', 'NETWORK_REMOVED', 'FIREWALL_REMOVED'):
                            self.assertIn(action, result.stdout)
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertNotIn('service:stop', result.stdout)
                        self.assertNotIn('NETWORK_REMOVED', result.stdout)


if __name__ == '__main__':
    unittest.main()

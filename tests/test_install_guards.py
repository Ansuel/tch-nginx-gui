"""Exercise first-install UCI layouts and already stopped procd services."""

from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'decompressed/gui_file'
HELPER = (ROOT / 'usr/share/transformer/scripts/ispConfigHelper.sh').read_text()
NETWORK = (ROOT / 'etc/modgui_scripts/06_network.sh').read_text()


class InstallGuards(unittest.TestCase):
    def test_tim_without_voice_stack_and_with_existing_voice_settings(self):
        function = HELPER[HELPER.index('setup_ISP() {'):HELPER.index('autodetect_isp()')]
        harness = r'''
logecho() { :; }
check_clean() { :; }
cwmp_specific_TIM() { :; }
restart_dnsmasq=0
uci() {
    [ "$1" != -q ] || shift
    [ "$2" != -q ] || set -- "$1" "$3"
    case "$1:$2" in
        get:env.var.serial) echo serial ;;
        get:env.var.oui) echo oui ;;
        get:dhcp.dnsmasq.server) echo 151.99.125.1 ;;
        get:mmpbxrvsipnet.sip_net) [ "$VOICE" != absent ] && echo sip_net ;;
        get:mmpbxrvsipnet.sip_net.user_param_value) [ "$VOICE" != custom ] || echo custom ;;
        set:modgui.var.ppp_mgmt=*|set:modgui.var.ppp_realm_ipv6=*) return 0 ;;
        set:mmpbxrvsipnet.sip_net.user_param_value=phone)
            [ "$VOICE" != absent ] || { echo 'uci: Invalid argument' >&2; return 1; }
            echo phone ;;
        *) echo "Unexpected UCI call: $*" >&2; return 99 ;;
    esac
}
'''
        for voice in ('absent', 'empty', 'custom'):
            with self.subTest(voice=voice):
                result = subprocess.run(
                    ['sh', '-c', 'VOICE=$1\n' + harness + function + '\nsetup_ISP TIM', 'test', voice],
                    text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, '')
                self.assertEqual(result.stdout.strip(), 'phone' if voice == 'empty' else '')

    def test_dnsmasq_migration_preserves_and_repairs_pool_bindings(self):
        function = NETWORK[NETWORK.index('check_dnsmasq_name() {'):NETWORK.index('update_dhcp_config()')]
        harness = r'''
logecho() { :; }
restart_dnsmasq=0
uci() {
    [ "$1" != -q ] || shift
    [ "$1" != -X ] || shift
    case "$1:$2" in
        get:dhcp.dnsmasq) [ "$LAYOUT" = named ] || [ "$LAYOUT" = both ] || return 1; echo dnsmasq ;;
        get:dhcp.dnsmasq_lan) [ "$LAYOUT" = factory ] || [ "$LAYOUT" = both ] || return 1; echo dnsmasq ;;
        'get:dhcp.@dnsmasq[0]')
            [ "$LAYOUT" = anonymous ] || [ "$LAYOUT" = factory ] || return 1
            echo dnsmasq ;;
        rename:dhcp.dnsmasq_lan=dnsmasq)
            [ "$LAYOUT" = factory ] || return 99
            LAYOUT=named; echo rename-lan ;;
        'rename:dhcp.@dnsmasq[0]=dnsmasq')
            [ "$LAYOUT" = anonymous ] || { echo wrong-section >&2; return 99; }
            LAYOUT=named; echo rename-anonymous ;;
        set:dhcp.dnsmasq=dnsmasq)
            [ "$LAYOUT" = missing ] || { echo duplicate >&2; return 99; }
            LAYOUT=named; echo create ;;
        show:dhcp)
            printf "dhcp.lan.instance='%s'\n" "$LAN_INSTANCE"
            printf "dhcp.guest.instance='dnsmasq_guest'\n" ;;
        set:dhcp.lan.instance=dnsmasq) LAN_INSTANCE=dnsmasq; echo bind-lan ;;
        *) echo "Unexpected UCI call: $*" >&2; return 99 ;;
    esac
}
'''
        cases = [
            ('anonymous', '', ['rename-anonymous']),
            ('missing', '', ['create']),
            ('factory', 'dnsmasq_lan', ['rename-lan', 'bind-lan']),
            ('named', 'dnsmasq_lan', ['bind-lan']),
            ('named', 'dnsmasq', []),
            ('named', 'custom', []),
            ('both', 'dnsmasq_lan', []),
        ]
        for layout, instance, expected in cases:
            with self.subTest(layout=layout, instance=instance):
                result = subprocess.run(
                    ['sh', '-c', 'LAYOUT=$1\nLAN_INSTANCE=$2\n' + harness + function + '''
check_dnsmasq_name || exit 1
echo restart=$restart_dnsmasq
restart_dnsmasq=0
check_dnsmasq_name || exit 1
echo restart=$restart_dnsmasq
''', 'test', layout, instance],
                    text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, '')
                self.assertEqual(result.stdout.splitlines(),
                                 expected + [f'restart={int(bool(expected))}', 'restart=0'])
        self.assertLess(NETWORK.index('\ncheck_dnsmasq_name '), NETWORK.index('\ncheck_isp_config\n'))



if __name__ == '__main__':
    unittest.main()

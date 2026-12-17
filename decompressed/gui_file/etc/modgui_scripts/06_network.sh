#!/bin/sh

. /etc/init.d/rootdevice

has_dsl_hardware() {
  [ -f /etc/config/xdsl ] || command -v xdslctl >/dev/null || command -v adslctl >/dev/null
}

has_integrated_gpon() {
  [ -f /rom/etc/init.d/gpon-uni ] &&
    [ -f /rom/usr/share/transformer/mappings/rpc/gpon.ploam.map ] &&
    ! has_dsl_hardware
}

add_ipoe() {
  if [ ! "$(uci -q get network.ipoe)" ]; then
    logecho "Adding ipoe in network config..."
    uci set network.ipoe=interface
    uci set network.ipoe.proto='dhcp'
    uci set network.ipoe.metric='1'
    uci set network.ipoe.reqopts='1 3 6 43 51 58 59'
    uci set network.ipoe.release='1'
    uci set network.ipoe.neighreachabletime='1200000'
    uci set network.ipoe.neighgcstaletime='2400'
    uci set network.ipoe.ipv6='1'
    uci commit network
  fi
}

remove_default_dns() {
  logecho "Removing default loopback DNS Servers..."
  uci -q del network.loopback.dns
  uci -q del network.loopback.dns_metric
}

setup_network() {
  #Set a pppoerelay empty interface if list is not present (UNO)
  if ! uci -q show network.lan | grep -q "lan.pppoerelay"; then
    uci -q add_list network.lan.pppoerelay=''
  fi
  sed -i -e 's/option pppoerelay/list pppoerelay/g' /etc/config/network

  #Set a waneth4 interface if not found (fix wizard on UNO)
  if ! has_integrated_gpon && [ ! "$(uci -q get network.waneth4)" ]; then
    uci -q add network device >/dev/null
    uci -q rename network.@device[-1]=waneth4
    uci -q set network.waneth4.enabled=1
    uci -q set network.waneth4.type=8021q
    uci -q set network.waneth4.name=waneth4
    uci -q set network.waneth4.vid=835
  fi
  ! has_integrated_gpon && [ ! "$(uci -q get network.waneth4.vid)" ] && uci -q set network.waneth4.vid=835

  #Set a wanptm0 interface if not found (fix wizard on UNO)
  if has_dsl_hardware && [ ! "$(uci -q get network.wanptm0)" ]; then
    uci -q add network device >/dev/null
    uci -q rename network.@device[-1]=wanptm0
    uci -q set network.wanptm0.enabled=1
    uci -q set network.wanptm0.type=8021q
    uci -q set network.wanptm0.name=wanptm0
    uci -q set network.wanptm0.vid=835

    #workaround to avoid who already setup the MST device vlan_wan on VLAN 835
    [ "$(uci -q get network.vlan_wan.vid)" = "835" ] && uci -q set network.wanptm0.vid=836
  fi
  has_dsl_hardware && [ ! "$(uci -q get network.wanptm0.vid)" ] && uci -q set network.wanptm0.vid=835
  has_dsl_hardware && [ ! "$(uci -q get network.wanptm0.ifname)" ] && uci -q set network.wanptm0.ifname=ptm0

  #Set a SSH_wan firewall rule if not found (fix SSH Wan not working)
  if [ ! "$(uci -q get firewall.SSH_wan)" ]; then
    uci -q add firewall rule >/dev/null
    uci -q rename firewall.@rule[-1]=SSH_wan
    uci -q set firewall.SSH_wan.src=wan
    uci -q set firewall.SSH_wan.name=SSH_wan
    uci -q set firewall.SSH_wan.target=DROP
    uci -q set firewall.SSH_wan.proto=tcp
    uci -q set firewall.SSH_wan.dest_port=22
    uci -q set firewall.SSH_wan.family=ipv4
    uci commit firewall
  fi

  #Rename ppp interface to wan to fix problem with TG800 strange Telstra configuration
  if [ ! "$(uci -q get network.wan.ifname)" ] && [ "$(uci -q get network.ppp)" ]; then
    [ "$(uci -q get network.wan)" ] && uci del network.wan #something is creating wan block with some missing path (wansensing?)
    uci rename network.ppp=wan
  fi

  #Set missing wan path (Xtream 35B Fastweb)
  if ! uci -q show network.wan | grep -q "wan.password"; then
    uci set network.wan.password='password'
  fi

  #Set missing wan path (Telstra)
  [ ! "$(uci -q get network.wan.auto)" ] && uci set network.wan.auto='1'

  if [ ! "$(uci get -q network.config.wan_mode)" ]; then
    uci set network.config="config"
    uci set network.config.wan_mode="$(uci get -q network.wan.proto)"
  fi

  uci commit network
}

fix_missing_ula_prefix() (
  generator="/rom/etc/uci-defaults/12_network-generate-ula"

  #Only repair an uninitialised ULA, never replace an existing subnet
  #or undo an explicit disable ("none" / a saved ula_prefix_backup).
  [ "$(uci -q get network.globals)" = "globals" ] || return 0
  prefix="$(uci -q get network.globals.ula_prefix)"
  case "$prefix" in
    ""|auto) ;;
    *) return 0 ;;
  esac
  [ -z "$(uci -q get network.globals.ula_prefix_backup)" ] || return 0
  [ -r "$generator" ] || return 0

  logecho "Regenerating missing IPv6 ULA prefix..."
  uci set network.globals.ula_prefix=auto || return 0
  if sh "$generator"; then
    generated_prefix="$(uci -q get network.globals.ula_prefix)"
    case "$generated_prefix" in
      ""|auto|none) ;;
      *) uci commit network; return 0 ;;
    esac
  fi

  #Do not leave the temporary 'auto' value behind if the firmware helper fails.
  logecho "Unable to generate IPv6 ULA prefix; restoring previous setting"
  if [ -n "$prefix" ]; then
    uci set "network.globals.ula_prefix=$prefix"
  else
    uci -q delete network.globals.ula_prefix
  fi
  uci commit network
)

puryfy_wan_interface() { #creano problemi di dns per chissa'  quale diavolo di motivo... Ma l'utilitÃ  di sta roba eh telecom ?
  logecho "Purify WAN network config..."
  uci -q del network.wan.keepalive
  uci -q del network.wan.graceful_restart
  uci -q del network.wan_ipv6.keepalive
  uci -q del network.wan_ipv6.graceful_restart
}

fix_dns_dhcp_bug() {
  logecho "Fix DNS bug, make sure odhcp is enabled"
  #SET odhcpd MAINDHCP to 0 to use dnsmasq for ipv4
  if [ "$(uci get -q dhcp.odhcpd.maindhcp)" = "1" ]; then
    logecho "Setting odhcpd not maindhcp"
    uci set dhcp.odhcpd.maindhcp="0"
    /etc/init.d/odhcpd restart
    restart_dnsmasq=1
  fi
  #Check to see if odhcpd is running
  if [ ! "$(pgrep odhcpd)" ]; then
    logecho "Starting odhcpd"
    /etc/init.d/odhcpd start
  fi
  #reenable it to make ipv6 works
  if [ -n "$(find /etc/rc.d/ -iname *odhcpd*)" ]; then
    logecho "Enabling odhcpd on boot"
    /etc/init.d/odhcpd enable
  fi
}

check_dnsmasq_name() {
  local dnsmasq_type binding
  logecho "Checking and fixing dnsmasq daemon naming..."
  dnsmasq_type="$(uci -q get dhcp.dnsmasq)"

  if [ "$dnsmasq_type" != dnsmasq ]; then
    if [ -z "$dnsmasq_type" ] && [ "$(uci -q get dhcp.dnsmasq_lan)" = dnsmasq ]; then
      uci rename dhcp.dnsmasq_lan=dnsmasq || return 1
    elif [ -z "$dnsmasq_type" ] && uci -q get 'dhcp.@dnsmasq[0]' >/dev/null; then
      uci rename 'dhcp.@dnsmasq[0]=dnsmasq' || return 1
    else
      uci set dhcp.dnsmasq=dnsmasq || return 1
    fi
    restart_dnsmasq=1
  fi

  # Update bindings after a rename, including installations already migrated.
  if [ "$(uci -q get dhcp.dnsmasq_lan)" != dnsmasq ]; then
    for binding in $(uci -q -X show dhcp | sed -n "s/^\(dhcp\.[^.]*\.instance\)='dnsmasq_lan'$/\1/p"); do
      uci set "$binding=dnsmasq" || return 1
      restart_dnsmasq=1
    done
  fi
}

update_dhcp_config() {
  logecho "Sync DHCP configuration for new GUI"
  if [ "$(uci get -q dhcp.lan.dhcpv4)" ]; then
    #REMOVE DHCPV4 this is for odhcpd daemon to tell him to run also for ipv4 dhcp...
    #by removing the entities we solve the problem
    uci del dhcp.lan.dhcpv4
  fi
  if [ ! "$(uci get -q dhcp.lan.ignore)" ]; then
    uci set dhcp.lan.ignore='0'
  fi
  uci commit dhcp
}

wan_sensing_clean() {
  if has_integrated_gpon; then
    # Use the firmware's GBE/GPON state machine and matching helpers.
    local path
    for path in /etc/wansensing/L2Main.lua /usr/lib/lua/wansensingfw/scripthelpers.lua; do
      if [ -f "/rom$path" ]; then
        cp "/rom$path" "$path" || logecho "Could not restore native WAN sensing file $path"
      fi
    done
    return
  fi
  logecho "Attempt to clean the wansensing script from hardcoded interfaces..."
  #This will try to clean every hardcoded setting from isp config
  if [ -f /etc/wansensing/L2EntryExit.lua ]; then
    sed -i '/[cC][wW][mM][pP][dD]/d' /etc/wansensing/L2EntryExit.lua
    sed -i '/mtu= "1500"/{N;d}' /etc/wansensing/L2EntryExit.lua
    sed -i '/[mM][tT][uU]/d' /etc/wansensing/L2EntryExit.lua
    sed -i '/vlan = default_vlan/{N;d}' /etc/wansensing/L2EntryExit.lua
    sed -i '/vci/d' /etc/wansensing/L2EntryExit.lua
    sed -i '/vpi/d' /etc/wansensing/L2EntryExit.lua
    sed -i '/enc/d' /etc/wansensing/L2EntryExit.lua
    sed -i '/ulp/d' /etc/wansensing/L2EntryExit.lua
    sed -i '/"proto", "pppoa"/d' /etc/wansensing/L2EntryExit.lua
    sed -i '/"proto", "pppoe"/d' /etc/wansensing/L2EntryExit.lua
  fi
  if [ -f /etc/wansensing/L3EntryExit.lua ]; then
    sed -i '/delete_interface("wan")/d' /etc/wansensing/L3EntryExit.lua
    sed -i '/copy_interface/d' /etc/wansensing/L3EntryExit.lua
    sed -i '/delete("network", "ipoe"/d' /etc/wansensing/L3EntryExit.lua
  fi
  if [ -f /etc/wansensing/L3PPPEntryExit.lua ]; then
    sed -i '/delete_interface("wan")/d' /etc/wansensing/L3PPPEntryExit.lua
    sed -i '/copy_interface/d' /etc/wansensing/L3PPPEntryExit.lua
    sed -i '/"ppp"/d' /etc/wansensing/L3PPPEntryExit.lua
  fi
  if [ -f /etc/wansensing/L3DHCPSenseEntryExit.lua ]; then
    sed -i '/delete_interface("wan")/d' /etc/wansensing/L3DHCPSenseEntryExit.lua
    sed -i '/"ppp"/d' /etc/wansensing/L3DHCPSenseEntryExit.lua
    sed -i '/copy_interface/d' /etc/wansensing/L3DHCPSenseEntryExit.lua
    sed -i '/"network", "ipoe"/d' /etc/wansensing/L3DHCPSenseEntryExit.lua
    sed -i '/"wan", "auto"/d' /etc/wansensing/L3DHCPSenseEntryExit.lua
    sed -i '/"wan6", "auto"/d' /etc/wansensing/L3DHCPSenseEntryExit.lua
  fi
}

clean_cups_block_rule() {
  logecho "Cleaning cups firewall rule..."
  firewall_change=0
  for ret in $(uci show firewall | grep CUPS-lan | sed 's|.name.*||'); do
    uci del "$ret"
    firewall_change=1
  done
  if [ $firewall_change -eq 1 ]; then
    logecho "Restarting firewall..."
    uci commit firewall
    /etc/init.d/firewall restart 2>/dev/null
  fi
}

unlock_ssh_wan_tiscali() {
  logecho "Unlocking SSH for Tiscali firmware"
  if [ "$(uci get -q firewall.wan_SSH_rule1)" ]; then
    uci del firewall.wan_SSH_rule1
    uci commit firewall
  fi
  if [ "$(uci get -q firewall.wan_SSH_rule5)" ]; then
    uci del firewall.wan_SSH_rule5
    uci commit firewall
  fi
}

disable_tcp_Sack() {
  logecho "Apply CVE 2019-11477 workaround"
  if grep -q 'net.ipv4.tcp_sack' /etc/sysctl.conf; then
    sed -i 's/\(net.ipv4.tcp_sack=\)1/\10/g' /etc/sysctl.conf
    sysctl -p 2>/dev/null 1>/dev/null
  elif ! grep -q 'net.ipv4.tcp_sack=0' /etc/sysctl.conf; then
    echo -e "\n" >>/etc/sysctl.conf
    echo "# disable tcp_sack for CVE 2019-11477" >>/etc/sysctl.conf
    echo "net.ipv4.tcp_sack=0" >>/etc/sysctl.conf
    sysctl -p 2>/dev/null 1>/dev/null
  fi
}

check_xtm_atmwan() {
  has_dsl_hardware && [ -f /etc/config/xtm ] || return 0
  logecho "Checking atmdevice interface naming..."
  if [ -z "$(uci -q get xtm.atmwan)" ]; then
    uci set xtm.atmwan=atmdevice
    uci set xtm.atmwan.ulp='eth'
    uci set xtm.atmwan.vpi='8'
    uci set xtm.atmwan.vci='35'
    uci set xtm.atmwan.path='fast'
    uci set xtm.atmwan.enc='llc'
    uci commit xtm
  fi
}

install_cwmp_start_guard() (
  script="$1"
  entry="$2"
  insertion="$3"
  guard='  [ "$(uci -q get cwmpd.cwmpd_config.state)" = "0" ] && return 0'

  [ -f "$script" ] || exit 0
  grep -F -x "$guard" "$script" >/dev/null && exit 0
  [ "$(grep -c "$entry" "$script")" = 1 ] || exit 1

  patched="$(mktemp "${script}.XXXXXX")" || exit 1
  if cp -p "$script" "$patched" &&
    sed "/$entry/$insertion\\
$guard" "$script" > "$patched" &&
    sh -n "$patched" && mv -f "$patched" "$script"; then
    exit 0
  fi
  rm -f "$patched"
  exit 1
)

patch_cwmp_init_scripts() {
  install_cwmp_start_guard "$1/cwmpd" \
    '^[[:space:]]*start_service[[:space:]]*([[:space:]]*)[[:space:]]*{[[:space:]]*$' a ||
    logecho "Could not install CWMP start guard"

  # Older firmware registers CWMP from a separate boot script after waiting for VoIP.
  install_cwmp_start_guard "$1/cwmpdboot" \
    '^[[:space:]]*procd_open_service[[:space:]]' i ||
    logecho "Could not install legacy CWMP boot guard"
}

check_isp_config() {
  if [ -x /etc/init.d/cwmpd ]; then
    patch_cwmp_init_scripts /etc/init.d
    if [ "$(uci -q get cwmpd.cwmpd_config.state)" = "0" ]; then
      /usr/share/transformer/scripts/ispConfigHelper.sh cwmp ||
        logecho "Could not stop disabled CWMP service"
    fi
  fi
  /usr/share/transformer/scripts/ispConfigHelper.sh refresh
}

#Check device type and execute specific actions
device_type="$(uci get -q env.var.prod_friendly_name)"

check_dnsmasq_name   #ISP setup needs the named section, including on first install
uci commit dhcp
check_isp_config
add_ipoe             #Needed to fix wizard
remove_default_dns   #tim sets his dns on to of the loopback interface
setup_network        #Fix some missing network value
fix_missing_ula_prefix #Regenerate an uninitialised IPv6 ULA using the firmware helper
puryfy_wan_interface #remove gracefull restart, could give problem
fix_dns_dhcp_bug     #disable odhcpd as ipv6 is currently broken
update_dhcp_config   #DHCP sync
wan_sensing_clean    #Wansensing clean utility
clean_cups_block_rule
[ "$device_type" = "MediaAccess TG789vac v2" ] && unlock_ssh_wan_tiscali
disable_tcp_Sack
check_xtm_atmwan #needed for UNO firmware

# Expand interface rules inside the owning dnsmasq instance on each start/reload.
if ! grep -q 'modgui_interface_dns' /etc/init.d/dnsmasq &&
   grep -q 'config_list_foreach "$cfg" "server" append_server' /etc/init.d/dnsmasq; then
    sed -i '/config_list_foreach "$cfg" "server" append_server/a\
    modgui_interface_dns() {\
        local target\
        for target in $(lua /usr/share/transformer/scripts/interface-dns.lua "$1"); do\
            append_server "$target"\
        done\
    }\
    config_list_foreach "$cfg" "interface_dns" modgui_interface_dns
' /etc/init.d/dnsmasq
    uci -q show dhcp | grep -q '\.interface_dns=' && restart_dnsmasq=1
fi

logecho "Restarting dnsmasq if needed..."
if [ "$restart_dnsmasq" -eq 1 ]; then
  uci commit
  /etc/init.d/dnsmasq restart
fi

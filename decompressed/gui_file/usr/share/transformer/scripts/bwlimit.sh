#!/bin/sh
# Per-device bandwidth limiter (by MAC address) for the LAN bridge.
#
#   bwlimit.sh apply    rebuild the limits from /etc/config/bwlimit (also used at boot)
#   bwlimit.sh stop     remove every limit and restore Fast Cache
#   bwlimit.sh status   show the state and the tc counters
#
# Download (towards the device): HTB classes on the egress of every bridge port.
# Upload   (from the device):    policing on the ingress of every bridge port.
# Working on the ports (not on the bridge itself) also limits the traffic that is
# only bridged, as when the gateway is used as an access point. Traffic forwarded
# between two Ethernet ports by the hardware switch never reaches Linux and
# cannot be limited.
# Devices are matched on their MAC address (inside the Ethernet header), so it
# works with changing IP addresses and with IPv6 too.
#
# Our objects are easy to tell apart and are the only ones ever removed:
#   egress root qdisc handle 7000:, ingress filters with priority 7000.

TC="${TC_BIN:-tc}"
STATUS_FILE="${BWLIMIT_STATUS:-/tmp/bwlimit.status}"
STATE_DIR="${BWLIMIT_STATE:-/tmp}"
MARK_INGRESS="$STATE_DIR/bwlimit.ingress"   # .<port>: we created its ingress qdisc
SYSNET="${BWLIMIT_SYSNET:-/sys/class/net}"
MARK_FC="$STATE_DIR/bwlimit.fastcache"      # we turned Fast Cache off

PRIO=7000
ROOT=7000
DEFAULT_MINOR=ffff
LINK_RATE="10000mbit"

log() {
  logger -t bwlimit "$*" 2>/dev/null
  return 0
}

set_status() {   # state message rules
  {
    echo "state=$1"
    echo "message=$2"
    echo "rules=${3:-0}"
  } > "$STATUS_FILE" 2>/dev/null
  log "$1: $2"
}

# Mbit/s (decimals allowed) -> kbit/s as an integer, 0 when invalid or unlimited
to_kbit() {
  case "$1" in
    ''|*[!0-9.]*|*.*.*|.) echo 0; return ;;
  esac
  awk -v v="$1" 'BEGIN { k = int(v * 1000 + 0.5); if (k < 8) k = 0; if (k > 10000000) k = 10000000; print k }'
}

valid_mac() {
  case "$1" in
    [0-9a-fA-F][0-9a-fA-F]:[0-9a-fA-F][0-9a-fA-F]:[0-9a-fA-F][0-9a-fA-F]:[0-9a-fA-F][0-9a-fA-F]:[0-9a-fA-F][0-9a-fA-F]:[0-9a-fA-F][0-9a-fA-F]) return 0 ;;
  esac
  return 1
}

# Ethernet header matches (offsets are relative to the network header)
#   destination MAC: bytes 0-1 at -14, bytes 2-5 at -12
#   source MAC:      bytes 0-3 at -8,  bytes 4-5 at -4
match_dst() {
  set -- $(echo "$1" | tr 'A-F' 'a-f' | tr ':' ' ')
  echo "match u16 0x$1$2 0xffff at -14 match u32 0x$3$4$5$6 0xffffffff at -12"
}

match_src() {
  set -- $(echo "$1" | tr 'A-F' 'a-f' | tr ':' ' ')
  echo "match u32 0x$1$2$3$4 0xffffffff at -8 match u16 0x$5$6 0xffff at -4"
}

hex() {
  printf '%x' "$1"
}

# Load the enabled device rules as lines "mac down_kbit up_kbit"
load_rules() {
  local name mac down up enabled
  for name in $(uci -q show bwlimit | sed -n 's/^bwlimit\.\([^.=]*\)=device$/\1/p'); do
    enabled="$(uci -q get bwlimit.$name.enabled)"
    [ "$enabled" = "0" ] && continue
    mac="$(uci -q get bwlimit.$name.mac)"
    valid_mac "$mac" || continue
    down="$(to_kbit "$(uci -q get bwlimit.$name.down)")"
    up="$(to_kbit "$(uci -q get bwlimit.$name.up)")"
    [ "$down" -gt 0 ] || [ "$up" -gt 0 ] || continue
    echo "$mac $down $up"
  done
}

root_qdisc_line() {
  "$TC" qdisc show dev "$1" 2>/dev/null | grep ' root ' | head -n 1
}

lan_dev() {
  local dev
  dev="$(uci -q get bwlimit.config.lan_if)"
  echo "${dev:-br-lan}"
}

# Ports of the bridge, or the interface itself when it is not a bridge
lan_ports() {
  local port found=""
  for port in "$SYSNET/$1/brif/"*; do
    [ -e "$port" ] || continue
    found=1
    echo "${port##*/}"
  done
  [ -n "$found" ] || echo "$1"
}

# Remove only what we created
teardown_dev() {
  local dev="$1"
  if root_qdisc_line "$dev" | grep -q "htb ${ROOT}:"; then
    "$TC" qdisc del dev "$dev" root >/dev/null 2>&1
  fi
  "$TC" filter del dev "$dev" parent ffff: prio $PRIO >/dev/null 2>&1
  if [ -f "$MARK_INGRESS.$dev" ]; then
    "$TC" qdisc del dev "$dev" ingress >/dev/null 2>&1
    rm -f "$MARK_INGRESS.$dev"
  fi
}

teardown() {   # bridge
  local dev
  # an older version worked on the bridge itself
  if [ -f "$MARK_INGRESS" ]; then
    : > "$MARK_INGRESS.$1"
    rm -f "$MARK_INGRESS"
  fi
  for dev in $( { echo "$1"; lan_ports "$1"; } | sort -u ); do
    teardown_dev "$dev"
  done
}

# Fast Cache lets routed flows skip tc, so limits would not apply to them
fastcache_off() {
  [ "$(uci -q get bwlimit.config.disable_fastcache)" = "0" ] && return 0
  command -v fcctl >/dev/null 2>&1 || return 0
  if [ ! -f "$MARK_FC" ]; then
    fcctl disable >/dev/null 2>&1
    : > "$MARK_FC"
  fi
  fcctl flush >/dev/null 2>&1
}

fastcache_restore() {
  [ -f "$MARK_FC" ] || return 0
  rm -f "$MARK_FC"
  command -v fcctl >/dev/null 2>&1 || return 0
  [ "$(uci -q get fcctlsettings.state.enabled)" = "0" ] || fcctl enable >/dev/null 2>&1
}

add_leaf() {   # dev parent_classid leaf_handle
  "$TC" qdisc add dev "$1" parent "$2" handle "$3": fq_codel >/dev/null 2>&1 ||
    "$TC" qdisc add dev "$1" parent "$2" handle "$3": sfq perturb 10 >/dev/null 2>&1
  return 0
}

shape_download() {   # dev rules
  local dev="$1" rules="$2" i=0 mac down up minor
  local err

  err="$("$TC" qdisc replace dev "$dev" root handle ${ROOT}: htb default $DEFAULT_MINOR 2>&1)" || {
    log "download shaper on $dev: $err"
    return 1
  }
  "$TC" class add dev "$dev" parent ${ROOT}: classid ${ROOT}:1 htb rate $LINK_RATE >/dev/null 2>&1
  "$TC" class add dev "$dev" parent ${ROOT}:1 classid ${ROOT}:$DEFAULT_MINOR htb rate $LINK_RATE ceil $LINK_RATE >/dev/null 2>&1
  add_leaf "$dev" ${ROOT}:$DEFAULT_MINOR $(hex $((0x8000 + 0xfff)))

  echo "$rules" | while read -r mac down up; do
    [ "$down" -gt 0 ] || continue
    i=$((i + 1))
    minor=$(hex $((0x10 + i)))
    "$TC" class add dev "$dev" parent ${ROOT}:1 classid ${ROOT}:$minor htb rate ${down}kbit ceil ${down}kbit quantum 1514 >/dev/null 2>&1
    add_leaf "$dev" ${ROOT}:$minor $(hex $((0x8000 + i)))
    "$TC" filter add dev "$dev" parent ${ROOT}: protocol all prio $PRIO u32 $(match_dst "$mac") flowid ${ROOT}:$minor >/dev/null 2>&1
  done
  return 0
}

police_upload() {   # dev rules
  local dev="$1" rules="$2" burst

  if ! "$TC" qdisc show dev "$dev" 2>/dev/null | grep -q 'qdisc ingress'; then
    "$TC" qdisc add dev "$dev" handle ffff: ingress >/dev/null 2>&1 || {
      return 1
    }
    : > "$MARK_INGRESS.$dev"
  fi

  echo "$rules" | while read -r mac down up; do
    [ "$up" -gt 0 ] || continue
    # burst: about 100 ms of traffic, between 32 KB and 4 MB
    burst=$((up * 125 / 10))
    [ "$burst" -lt 32768 ] && burst=32768
    [ "$burst" -gt 4194304 ] && burst=4194304
    "$TC" filter add dev "$dev" parent ffff: protocol all prio $PRIO u32 $(match_src "$mac") police rate ${up}kbit burst $burst drop flowid :1 >/dev/null 2>&1
  done
  return 0
}

# Another shaper (for example the QoS service) already owns the egress of the port
foreign_shaper() {
  root_qdisc_line "$1" | grep -v "htb ${ROOT}:" | grep -q -E 'qdisc (htb|hfsc|cbq|prio|tbf|drr|cake|ets|mqprio) '
}

do_apply() {
  local dev port rules count down_rules up_rules applied conflicts down_failed up_failed message

  command -v "$TC" >/dev/null 2>&1 || { set_status error "tc not found" 0; return 0; }

  dev="$(lan_dev)"
  ip link show "$dev" >/dev/null 2>&1 || { set_status error "interface $dev not found" 0; return 0; }

  teardown "$dev"

  if [ "$(uci -q get bwlimit.config.enabled)" != "1" ]; then
    fastcache_restore
    set_status inactive "limiter disabled" 0
    return 0
  fi

  rules="$(load_rules)"
  if [ -z "$rules" ]; then
    fastcache_restore
    set_status inactive "no device has a limit" 0
    return 0
  fi
  count="$(echo "$rules" | wc -l | tr -d ' ')"
  down_rules="$(echo "$rules" | awk '$2 > 0')"
  up_rules="$(echo "$rules" | awk '$3 > 0')"

  applied=""
  conflicts=""
  down_failed=""
  up_failed=""
  for port in $(lan_ports "$dev"); do
    if [ -n "$down_rules" ]; then
      if foreign_shaper "$port"; then
        conflicts="$conflicts $port"
      elif shape_download "$port" "$rules"; then
        applied=1
      else
        down_failed="$down_failed $port"
      fi
    fi
    if [ -n "$up_rules" ]; then
      if police_upload "$port" "$rules"; then
        applied=1
      else
        up_failed="$up_failed $port"
      fi
    fi
  done

  if [ -n "$applied" ]; then
    fastcache_off
  else
    fastcache_restore
  fi

  message=""
  [ -z "$conflicts" ] || message="download limits skipped, another traffic shaper (QoS enabled?) on:$conflicts. "
  [ -z "$down_failed" ] || message="${message}cannot create the download shaper on:$down_failed. "
  [ -z "$up_failed" ] || message="${message}cannot create the upload limiter on:$up_failed."

  if [ -n "$message" ]; then
    set_status error "$message" "$count"
  else
    set_status active "limits applied on $dev" "$count"
  fi
  return 0
}

do_stop() {
  command -v "$TC" >/dev/null 2>&1 && teardown "$(lan_dev)"
  fastcache_restore
  set_status inactive "stopped" 0
}

do_status() {
  local port
  cat "$STATUS_FILE" 2>/dev/null
  for port in $(lan_ports "$(lan_dev)"); do
    echo "--- download classes ($port)"
    "$TC" -s class show dev "$port" 2>/dev/null
    echo "--- upload filters ($port)"
    "$TC" -s filter show dev "$port" parent ffff: 2>/dev/null
  done
}

case "$1" in
  apply|start|restart|reload) do_apply ;;
  stop) do_stop ;;
  status) do_status ;;
  *) echo "Usage: $0 apply|stop|status" >&2; exit 2 ;;
esac
exit 0

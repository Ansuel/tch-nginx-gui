#!/bin/sh
# Enable or disable the mmpbx SIP extensions plugin (modgui.var.mmpbx_sipdev).
# commitapply starts the actions detached (start-stop-daemon -b): lasync kills the process group after 30 s.

PAYLOAD=/usr/share/modgui/mmpbxrvsipdev
PLUGIN=/usr/lib/mmpbx/libmmpbxrvsipdev.so
CAPN=/usr/lib/libcapn.so.1
CONF=/etc/config/mmpbxrvsipdev
SAVED=/etc/modgui-mmpbxrvsipdev.config
GOOD=/etc/modgui-mmpbxrvsipdev.good
STOCK_PLUGIN=/rom/usr/lib/mmpbx/libmmpbxrvsipdev.so

log() { logger -t mmpbx_sipdev "$*"; }
hash_of() { sha256sum "$1" | cut -d' ' -f1; }

switch_off() {
  uci set modgui.var.mmpbx_sipdev=0
  uci commit modgui
}

refuse() {
  log "refused: $*"
  switch_off
  exit 1
}

# Delete the device sections named in the arguments (default: every sip_dev_N), the
# maps that point only to them, and their entries in the device lists of the other maps.
remove_sipdev_refs() {
  uci -q show mmpbx | awk -v q="'" -v names=" $* " '
    function mine(n) { return names == "  " ? n ~ /^sip_dev_[0-9]$/ : index(names, " " n " ") > 0 }
    function flush(   i, n, all, any) {
      if (sec == "") return
      n = split(devs, d, " "); all = (n > 0); any = 0
      for (i = 1; i <= n; i++) if (mine(d[i])) any = 1; else all = 0
      if (any && all) print "delete mmpbx." sec
      else if (any) for (i = 1; i <= n; i++) if (mine(d[i])) print "del_list mmpbx." sec ".device=" d[i]
      sec = ""; devs = ""
    }
    {
      line = $0; sub(/^mmpbx\./, "", line)
      if (line ~ /^sip_dev_[0-9]=/ && mine(substr(line, 1, 9))) { print "delete mmpbx." substr(line, 1, 9); next }
      if (match(line, /\.device=/)) {
        s = substr(line, 1, RSTART - 1); v = substr(line, RSTART + RLENGTH)
        gsub(q, "", v)
        if (s != sec) flush()
        sec = s; devs = v
      }
    }
    END { flush() }' | while read -r action target; do
    uci -q "$action" "$target"
  done
  uci commit mmpbx
}

# Move the plugin config aside, drop the references, then remove the plugin.
# The config must never outlive the plugin library: mmpbxd would fail to start.
# Returns 1, with plugin and config untouched, when the config cannot be moved.
uninstall() {
  if [ -e "$CONF" ]; then
    mv "$CONF" "$SAVED" || return 1
    chmod 600 "$SAVED"
  fi
  remove_sipdev_refs
  rm -f "$PLUGIN"
  if [ -e "$CAPN" ] && [ "$(hash_of "$CAPN")" = "$(hash_of "$PAYLOAD/libcapn.so.1")" ]; then
    rm -f "$CAPN"
  fi
}

# Copy through a temporary name: a loaded library must never be overwritten in place.
install_file() {
  cp "$1" "$2.new" && mv "$2.new" "$2" && return 0
  rm -f "$2.new"
  return 1
}

# Called with the lock held (fd 9). Closing fd 9 keeps mmpbxd, which the init script
# starts in the background, from holding the lock for as long as it runs.
restart_mmpbxd() { /etc/init.d/mmpbxd restart 9>&-; }

# Remember the config that just passed the health check; it holds the SIP password.
keep_good() { (umask 077; install_file "$CONF" "$GOOD"); }

# The published state can still be a stale RUNNING right after a restart call, so wait
# until it leaves RUNNING (the stop shows within seconds), then until RUNNING is back.
# 80 x 2 s covers a restart queued behind a failing start: ~95 s, then stop and start (~50 s).
healthy() {
  i=0
  while [ "$(uci -P /var/state -q get mmpbx.state)" = RUNNING ]; do
    [ "$i" -lt 15 ] || return 1
    sleep 2
    i=$((i + 1))
  done
  i=0
  while [ "$i" -lt 80 ]; do
    if ubus list mmpbxrvsipdev.registrar >/dev/null 2>&1 &&
       [ "$(uci -P /var/state -q get mmpbx.state)" = RUNNING ]; then
      return 0
    fi
    sleep 2
    i=$((i + 1))
  done
  return 1
}

# Remove the plugin and put the modem back to its state without it.
rollback() {
  uninstall
  switch_off
  restart_mmpbxd
  log "rolled back: $1"
  exit 1
}

check_platform() {
  [ "$(uname -m)" = armv7l ] || refuse "unsupported architecture"
  case "$(uname -r)" in 4.1.52*) ;; *) refuse "unsupported kernel" ;; esac
  for lib in librv_b2b librv_sips librv_sip; do
    [ -e "/usr/lib/$lib.so" ] || refuse "missing $lib.so"
  done
  [ ! -e "$STOCK_PLUGIN" ] || refuse "firmware ships its own plugin"
  if [ -e "$CAPN" ] && [ "$(hash_of "$CAPN")" != "$(hash_of "$PAYLOAD/libcapn.so.1")" ]; then
    refuse "foreign libcapn.so.1"
  fi
}

enable() {
  check_platform
  mkdir -p "$(dirname "$PLUGIN")"
  config_src="$PAYLOAD/mmpbxrvsipdev.default"
  [ -e "$SAVED" ] && config_src="$SAVED"
  if ! { install_file "$PAYLOAD/libcapn.so.1" "$CAPN" &&
         install_file "$PAYLOAD/libmmpbxrvsipdev.so" "$PLUGIN" &&
         { [ -e "$CONF" ] || install_file "$config_src" "$CONF"; }; }; then
    uninstall
    switch_off
    log "install failed, nothing restarted"
    exit 1
  fi
  write_refs
  restart_mmpbxd
  if healthy; then
    keep_good
    log "enabled"
    return 0
  fi
  rollback "plugin did not register"
}

disable() {
  if [ -e "$CONF" ] || [ -e "$PLUGIN" ]; then
    uninstall || { log "disable failed: cannot move the config aside"; exit 1; }
    restart_mmpbxd
    log "disabled"
  fi
}

# Mirror the mmpbxrvsipdev devices into mmpbx: add the device and a default outgoing
# map for each, drop the references of devices that no longer exist. No restart.
write_refs() {
  wanted=$(uci -q show mmpbxrvsipdev | awk -F'[.=]' '$3 == "device" && NF == 3 { print $2 }')
  # Facts from mmpbx: "dev X" per sip_dev_N device, "out X" per device in an outgoing
  # map, "prof P" for the first sip_profile_*.
  facts=$(uci -q show mmpbx | awk -v q="'" '
    { i = index($0, "="); key = substr($0, 1, i - 1); val = substr($0, i + 1); sub(/^mmpbx\./, "", key) }
    key !~ /\./ { type[key] = val; if (val == "profile" && key ~ /^sip_profile_/ && p == "") p = key
                   if (val == "device" && key ~ /^sip_dev_[0-9]$/) print "dev " key; next }
    key ~ /\.device$/ { sub(/\.device$/, "", key); gsub(q, "", val); out[key] = val }
    END { for (s in out) if (type[s] == "outgoing_map") { n = split(out[s], d, " "); for (j = 1; j <= n; j++) print "out " d[j] }
          if (p != "") print "prof " p }')
  profile=$(echo "$facts" | sed -n 's/^prof //p')
  orphans=
  for dev in $(echo "$facts" | sed -n 's/^dev //p'); do
    case " $wanted " in *" $dev "*) ;; *) orphans="$orphans $dev" ;; esac
  done
  for dev in $wanted; do
    uci set "mmpbx.$dev=device"
    uci set "mmpbx.$dev.config=mmpbxrvsipdev"
    echo "$facts" | grep -qx "out $dev" && continue
    if [ -z "$profile" ]; then log "no sip_profile_*, no outgoing map for $dev"; continue; fi
    uci set "mmpbx.outgoing_map_$dev=outgoing_map"
    uci set "mmpbx.outgoing_map_$dev.device=$dev"
    uci add_list "mmpbx.outgoing_map_$dev.profile=$profile"
    uci add_list "mmpbx.outgoing_map_$dev.priority=1"
  done
  [ -z "$orphans" ] || remove_sipdev_refs $orphans
  uci commit mmpbx
}

# Refresh the plugin if the payload changed, write the references, restart and check.
# A failed check puts the last good config back; if that fails too, roll back like enable.
sync_devices() {
  [ "$(uci -q get modgui.var.mmpbx_sipdev)" = 1 ] || return 0
  if [ -e "$PLUGIN" ] && [ "$(hash_of "$PLUGIN")" != "$(hash_of "$PAYLOAD/libmmpbxrvsipdev.so")" ]; then
    install_file "$PAYLOAD/libmmpbxrvsipdev.so" "$PLUGIN" || { log "plugin refresh failed, nothing restarted"; exit 1; }
  fi
  write_refs
  restart_mmpbxd
  if healthy; then
    keep_good
    log "synced"
    return 0
  fi
  if [ -e "$GOOD" ] && [ "$(hash_of "$GOOD")" != "$(hash_of "$CONF")" ] && install_file "$GOOD" "$CONF"; then
    write_refs
    restart_mmpbxd
    if healthy; then
      log "sync failed, restored last good config"
      return 0
    fi
  fi
  rollback "plugin did not register"
}

# One lock for both actions; the kernel drops it when the process dies.
case "$1" in
  sync|state) exec 9>/var/lock/mmpbx_sipdev.lock; flock 9 || { log "cannot take the lock"; exit 1; } ;;
esac

case "$1" in
  sync) sync_devices ;;
  state)
    if [ "$(uci -q get modgui.var.mmpbx_sipdev)" = 1 ]; then enable; else disable; fi
    ;;
  *)
    echo "usage: $0 state|sync" >&2
    exit 2
    ;;
esac

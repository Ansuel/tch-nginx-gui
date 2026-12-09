#!/bin/sh
# Enable or disable the mmpbx SIP extensions plugin (modgui.var.mmpbx_sipdev).

PAYLOAD=/usr/share/modgui/mmpbxrvsipdev
PLUGIN=/usr/lib/mmpbx/libmmpbxrvsipdev.so
CAPN=/usr/lib/libcapn.so.1
CONF=/etc/config/mmpbxrvsipdev
SAVED=/etc/modgui-mmpbxrvsipdev.config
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

# Delete every sip_dev_N device section, the maps that point only to them, and
# the sip_dev_N entries in the device lists of the other maps.
remove_sipdev_refs() {
  uci -q show mmpbx | awk -v q="'" '
    function flush(   i, n, all, any) {
      if (sec == "") return
      n = split(devs, d, " "); all = (n > 0); any = 0
      for (i = 1; i <= n; i++) if (d[i] ~ /^sip_dev_[0-9]$/) any = 1; else all = 0
      if (any && all) print "delete mmpbx." sec
      else if (any) for (i = 1; i <= n; i++) if (d[i] ~ /^sip_dev_[0-9]$/) print "del_list mmpbx." sec ".device=" d[i]
      sec = ""; devs = ""
    }
    {
      line = $0; sub(/^mmpbx\./, "", line)
      if (line ~ /^sip_dev_[0-9]=/) { print "delete mmpbx." substr(line, 1, 9); next }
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

healthy() {
  i=0
  while [ "$i" -lt 30 ]; do
    if ubus list mmpbxrvsipdev.registrar >/dev/null 2>&1 &&
       [ "$(uci -P /var/state -q get mmpbx.state)" = RUNNING ]; then
      return 0
    fi
    sleep 2
    i=$((i + 1))
  done
  return 1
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
  /etc/init.d/mmpbxd restart
  if healthy; then
    log "enabled"
    return 0
  fi
  uninstall
  switch_off
  /etc/init.d/mmpbxd restart
  log "rolled back: plugin did not register"
  exit 1
}

disable() {
  if [ -e "$CONF" ] || [ -e "$PLUGIN" ]; then
    uninstall || { log "disable failed: cannot move the config aside"; exit 1; }
    /etc/init.d/mmpbxd restart
    log "disabled"
  fi
}

case "$1" in
  state)
    if [ "$(uci -q get modgui.var.mmpbx_sipdev)" = 1 ]; then enable; else disable; fi
    ;;
  *)
    echo "usage: $0 state" >&2
    exit 2
    ;;
esac

#!/bin/sh
# Enable or disable the mmpbx SIP extensions plugin (modgui.var.mmpbx_sipdev).
# commitapply starts the actions detached (start-stop-daemon -b): lasync kills the process group after 30 s.

PAYLOAD=/usr/share/modgui/mmpbxrvsipdev
PLUGIN=/usr/lib/mmpbx/libmmpbxrvsipdev.so
CAPN=/usr/lib/libcapn.so.1
MMPBX_FILE=/etc/config/mmpbx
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

refs() { lua /usr/share/transformer/scripts/mmpbxSipdevRefs.lua "$1"; }

# Move the plugin config aside, drop the references, then remove the plugin.
# The config must never outlive the plugin library: mmpbxd would fail to start.
# Returns 1, with plugin and config untouched, when the config cannot be moved.
uninstall() {
  moved=0
  if [ -e "$CONF" ]; then
    mv "$CONF" "$SAVED" || return 1
    moved=1
    chmod 600 "$SAVED"
  fi
  if ! refs remove; then
    [ "$moved" = 0 ] || mv "$SAVED" "$CONF"
    return 1
  fi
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
keep_good() {
  (umask 077; install_file "$CONF" "$GOOD") || {
    rm -f "$GOOD"
    log "cannot save a recovery copy"
  }
}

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
  uninstall || { log "rollback failed: cannot remove SIP extensions"; exit 1; }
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

enable_plugin() {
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
  refs sync || rollback "cannot update device references"
  restart_mmpbxd
  if healthy; then
    keep_good
    log "enabled"
    return 0
  fi
  rollback "plugin did not register"
}

disable_plugin() {
  if [ -e "$CONF" ] || [ -e "$PLUGIN" ]; then
    uninstall || { log "disable failed: cannot remove SIP extensions"; exit 1; }
    restart_mmpbxd
    log "disabled"
  fi
}

# Refresh the plugin if the payload changed, write the references, restart and check.
# A failed check puts the last good config back; if that fails too, roll back like enable.
sync_devices() {
  [ "$(uci -q get modgui.var.mmpbx_sipdev)" = 1 ] || return 0
  if [ -e "$PLUGIN" ] && [ "$(hash_of "$PLUGIN")" != "$(hash_of "$PAYLOAD/libmmpbxrvsipdev.so")" ]; then
    install_file "$PAYLOAD/libmmpbxrvsipdev.so" "$PLUGIN" || { log "plugin refresh failed, nothing restarted"; exit 1; }
  fi
  # Keep a private snapshot only for this apply. Rebuilding defaults would
  # lose custom outgoing profiles and incoming/internal ring lists.
  before=$(mktemp /tmp/mmpbx-sipdev.XXXXXX) || exit 1
  trap 'rm -f "$before"' EXIT
  cp "$MMPBX_FILE" "$before" || { log "cannot back up mmpbx"; exit 1; }
  refs sync || { log "cannot update device references"; exit 1; }
  applied=$(hash_of "$MMPBX_FILE")
  restart_mmpbxd
  if healthy; then
    keep_good
    log "synced"
    return 0
  fi
  if [ -e "$GOOD" ] && [ "$(hash_of "$GOOD")" != "$(hash_of "$CONF")" ] && install_file "$GOOD" "$CONF"; then
    # A separate telephony save can occur during the health check.
    if [ -n "$applied" ] && [ "$(hash_of "$MMPBX_FILE")" = "$applied" ]; then
      (umask 077; install_file "$before" "$MMPBX_FILE") || rollback "cannot restore mmpbx"
    else
      log "mmpbx changed during restart, preserving concurrent edits"
    fi
    refs sync || rollback "cannot restore device references"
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
    if [ "$(uci -q get modgui.var.mmpbx_sipdev)" = 1 ]; then enable_plugin; else disable_plugin; fi
    ;;
  *)
    echo "usage: $0 state|sync" >&2
    exit 2
    ;;
esac

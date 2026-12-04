#!/bin/sh

# Install only on firmware with the native Quantenna and MultiAP services.
if [ "$1" = "--install" ]; then
    service=/etc/init.d/multiap_agent
    launcher=/usr/share/modgui/easymesh/quantenna-agent.sh
    [ -x /etc/init.d/quantenna ] && [ -x "$service" ] && [ ! -L "$service" ] || exit 0
    command -v jsonfilter >/dev/null || exit 0
    command_line='^[[:blank:]]*procd_set_param command /usr/bin/multiap_agent -m ubus[[:blank:]]*$'
    [ "$(grep -c "$command_line" "$service")" = 1 ] || exit 0

    staged=$(mktemp "$service.modgui.XXXXXX") || exit 1
    trap 'rm -f "$staged"' EXIT
    trap 'exit 1' HUP INT TERM
    cp -p "$service" "$staged" &&
        sed "\|$command_line|s|command /usr/bin|command /bin/sh $launcher /usr/bin|" "$service" >"$staged" &&
        /bin/sh -n "$staged" &&
        mv -f "$staged" "$service"
    exit $?
fi

# Match the enabled BSSes that the native agent is configured to manage.
set -f
quantenna_bss=
for iface in $(uci -q get multiap.agent.bss_list | tr ',' ' '); do
    case "$iface" in ''|*[!a-zA-Z0-9_]*) continue ;; esac
    radio=$(uci -q get "wireless.$iface.device")
    [ -n "$radio" ] &&
        [ "$(uci -q get "wireless.$radio.type")" = quantenna ] &&
        [ "$(uci -q get "wireless.$radio.state")" = 1 ] &&
        [ "$(uci -q get "wireless.$iface.state")" = 1 ] &&
        quantenna_bss="$quantenna_bss $iface"
done

bss_ready() {
    local state bssid iface
    state=$(ubus -t 3 call wireless.ssid get '{}') || return 1
    for iface in $quantenna_bss; do
        [ "$(printf '%s' "$state" | jsonfilter -e "@.$iface.oper_state")" = 1 ] || return 1
        bssid=$(printf '%s' "$state" | jsonfilter -e "@.$iface.bssid")
        case "$bssid" in
            ''|00:00:00:00:00:00) return 1 ;;
        esac
    done
}

# Wait inside the supervised process. This leaves the rest of boot free to
# finish and lets procd stop the wait if the agent is disabled or restarted.
if [ -n "$quantenna_bss" ]; then
    read -r started idle </proc/uptime
    deadline=$((${started%%.*} + 90))
    until bss_ready; do
        read -r now idle </proc/uptime
        if [ "${now%%.*}" -ge "$deadline" ]; then
            logger -t multiap_agent "Quantenna was not ready after 90 seconds; starting agent"
            break
        fi
        sleep 2
    done
fi

exec "$@"

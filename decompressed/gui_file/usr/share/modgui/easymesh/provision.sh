#!/bin/sh

# Pick the fallback only when the firmware has no native MultiAP executable.
for binary in /usr/bin/multiap_agent /usr/sbin/multiap_agent /usr/bin/multiap_controller /usr/sbin/multiap_controller; do
    [ ! -x "$binary" ] || exit 0
done
[ -r /usr/lib/libcrypto.so.1.0.0 ] || [ -r /lib/libcrypto.so.1.0.0 ] || exit 0

abi=$(lua -e '
    local f = io.open("/bin/busybox", "rb")
    local h = f and f:read(52)
    if not h or #h ~= 52 or h:sub(1,5) ~= "\127ELF\1" then os.exit(1) end
    if h:byte(6) == 2 and h:sub(19,20) == "\0\8" then
        print("mips-be-uclibc")
    elseif h:byte(6) == 1 and h:sub(19,20) == "\40\0"
        and math.floor(h:byte(38) / 4) % 2 == 0 then
        print("armv7-glibc")
    else
        os.exit(1)
    end
') || exit 0
case "$(uname -m):$abi" in
    mips:mips-be-uclibc) [ -x /lib/ld-uClibc.so.0 ] || exit 0 ;;
    armv7*:armv7-glibc) [ -x /lib/ld-linux.so.3 ] || exit 0 ;;
    *) exit 0 ;;
esac

runtime="usr/sbin/easymesh-agent usr/libexec/easymesh-apply etc/init.d/easymesh-agent"
config=etc/config/easymesh_agent
complete=1
for path in $runtime; do
    [ -x "/$path" ] || complete=0
done
# Keep running and manually installed agents intact during a GUI upgrade.
[ "$complete" = 0 ] || exit 0
for path in $runtime etc/rc.d/S99easymesh-agent etc/rc.d/K10easymesh-agent; do
    if [ -e "/$path" ] || [ -L "/$path" ]; then
        echo "EasyMesh: existing incomplete installation at /$path"
        exit 1
    fi
done

available=$(df -Pk /etc | awk 'END {print $4}')
if ! [ "$available" -ge 128 ] 2>/dev/null; then
    echo "EasyMesh: insufficient space for the Ethernet booster"
    exit 1
fi

umask 077
stage=$(mktemp -d /tmp/modgui-easymesh.XXXXXX) || exit 1
installed=
success=0
trap 'if [ "$success" = 0 ]; then for path in $installed; do rm -f "/$path"; done; fi; rm -rf "$stage"' EXIT
trap 'exit 1' HUP INT TERM

archive="/usr/share/modgui/easymesh/easymesh-$abi.tar.gz"
tar -xzf "$archive" -C "$stage" || exit 1
rc=0
LD_BIND_NOW=1 "$stage/usr/sbin/easymesh-agent" >"$stage/probe" 2>&1 || rc=$?
if [ "$rc" != 2 ] || ! grep -q '^Usage:' "$stage/probe"; then
    echo "EasyMesh: the firmware runtime cannot load the Ethernet booster"
    exit 1
fi

for path in $runtime "$config"; do
    if [ "$path" = "$config" ] && { [ -e "/$path" ] || [ -L "/$path" ]; }; then
        continue
    fi
    mkdir -p "/${path%/*}" || exit 1
    installed="$installed $path"
    cp -p "$stage/$path" "/$path" || exit 1
done
success=1
echo "EasyMesh: Ethernet booster installed; configure it from the EasyMesh card"

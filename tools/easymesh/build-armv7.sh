#!/bin/sh
# Build an ARM EABI soft-float agent using an old glibc sysroot.
set -eu

if [ "$#" -ne 3 ]; then
    echo "Usage: $0 ARMEL_SYSROOT TARGET_LIBCRYPTO OUTPUT" >&2
    exit 2
fi
sysroot=$(cd "$1" && pwd)
crypto=$2
output=$3
source=$(cd "$(dirname "$0")" && pwd)
cc=${CC:-arm-linux-gnueabi-gcc}
lib="$sysroot/lib/arm-linux-gnueabi"
crt="$sysroot/usr/lib/arm-linux-gnueabi"
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
trap 'exit 1' HUP INT TERM

for module in agent wsc; do
    "$cc" -march=armv7-a -mfloat-abi=soft -marm -std=c99 -Os \
        -Wall -Wextra -Werror -fno-pie \
        -isystem "$sysroot/usr/include" -isystem "$sysroot/usr/include/arm-linux-gnueabi" \
        -c "$source/$module.c" -o "$build/$module.o"
done
"$cc" -nostartfiles -nodefaultlibs -no-pie -Wl,--dynamic-linker=/lib/ld-linux.so.3 \
    -Wl,-rpath-link,"$lib" -Wl,--allow-shlib-undefined -o "$output" \
    "$crt/crt1.o" "$crt/crti.o" "$build/agent.o" "$build/wsc.o" \
    "$crypto" "$lib/libc.so.6" "$lib/librt.so.1" "$crt/libc_nonshared.a" -lgcc "$crt/crtn.o"

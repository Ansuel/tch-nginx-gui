#!/bin/sh
# Rebuild the payload: build.sh <original-16.3-plugin> <output-dir>
# ZIG: zig command, e.g. ZIG="python3 -m ziglang" (pip install ziglang==0.17.1).
# patch_plugin.py needs pyelftools (pip install pyelftools).
set -eu
[ $# -eq 2 ] || { echo "usage: $0 <16.3 libmmpbxrvsipdev.so> <output-dir>" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$2"
# shellcheck disable=SC2086
${ZIG:-zig} cc -target arm-linux-gnueabi.2.27 -mcpu=cortex_a9 -O2 -shared -fPIC -s \
  -Wl,-soname,libcapn.so.1 -o "$2/libcapn.so.1" "$here/capn_stub.c"
python3 -I "$here/patch_plugin.py" "$1" "$2/libmmpbxrvsipdev.so"

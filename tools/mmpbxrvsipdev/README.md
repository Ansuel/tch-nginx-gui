# mmpbxrvsipdev payload tools

Build tools for the files in `decompressed/gui_file/usr/share/modgui/mmpbxrvsipdev/`:

- `libmmpbxrvsipdev.so`: the Technicolor mmpbx SIP device plugin (native SIP extensions), converted from firmware 16.3 to load on firmware 19.4.
- `libcapn.so.1`: a stub library built from `capn_stub.c`. It is installed in `/usr/lib`, never in `/usr/lib/mmpbx`.
- `SHA256SUMS`: checksums of the two files, in `sha256sum` format.

## Origin of the plugin

The original is `usr/lib/mmpbx/libmmpbxrvsipdev.so` from the tch-bank-dumps firmware dump `vbnt-j_CRF640-16.3.7413-660-RF`.
Its SHA-256 is `2c7b87da00b53e98117de7cc260666575c4989e3f7da06a858c03cd29bc3c420`.
The original is not stored in this repository.

## What `patch_plugin.py` changes

The 16.3 file is a uClibc plugin without section headers. The patch keeps the file size and changes only strings:

- NEEDED `libc.so.0` becomes `libc.so.6`.
- NEEDED `ld-uClibc.so.0` is repointed to the `libc.so.6` string.
- `.dynstr` import renames, same length: `mmDevInitialiseDeviceConfig` to `shDevInitialiseDeviceConfig`, `mmDevConstruct` to `shDevConstruct`, `mmConnRtcpConstruct` to `shConnRtcpConstruct`.
- The `Add auth account` log line (printed on every REGISTER at trace level above 3) loses `, auth_passwd=%s`: zero bytes replace the field, so the format ends before the password argument.

## What `capn_stub.c` provides

- The 17 `apn_*` functions of libcapn 1.x (Apple push). Every call fails with `APN_ERROR`, so push is off.
- `mmSdpPayloadGetId`, forwarded to `mmSdpPayloadGetPayloadType` of the 19.4 core.
- Three layout shims, `shDevInitialiseDeviceConfig`, `shDevConstruct` and `shConnRtcpConstruct`. The 19.4 core grew two structures: the device config from 0x54 to 0x60 bytes, and the RTCP connection data from 0x2c to 0x30 bytes. Without the shims the plugin fails in `mmDevConstruct` or crashes in `libmmswitch`. The shims take the 16.3 layout, convert it and call the real 19.4 function.

## Rebuild

```sh
pip install ziglang==0.17.1 pyelftools
ZIG="python3 -m ziglang" tools/mmpbxrvsipdev/build.sh /path/to/libmmpbxrvsipdev-16.3.so /tmp/out
```

`build.sh` writes both files to the output directory. `libcapn.so.1` is stripped (`-s`). The plugin output must equal the committed file, and
`tests/test_mmpbx_sipdev_payload.py` checks it when `MMPBXRVSIPDEV_163` points to the original.
After a change, regenerate `SHA256SUMS` with `sha256sum libmmpbxrvsipdev.so libcapn.so.1 > SHA256SUMS`.

## Limits

- Tested on DGA4132, firmware 19.4.0969 only. Other firmware versions can have other structure layouts: check the shims first.
- Push notifications (APN) are not supported.

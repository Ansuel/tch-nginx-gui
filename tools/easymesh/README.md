# EasyMesh Ethernet agent

Experimental EasyMesh R1 fallback for OpenWrt devices without a native MultiAP service. It manages one existing WPA2 AP on either 2.4 GHz or 5 GHz, using an Ethernet port already in the LAN bridge. The agent configures discovery, WSC, topology and Ethernet link metrics independently of the GUI. The service starts only when explicitly enabled and checks the conventional Technicolor native MultiAP binary paths before launching.

The GUI includes packages for **big-endian MIPS32 o32/uClibc** and **little-endian ARMv7 EABI soft-float/glibc**. Both use the firmware's `libcrypto.so.1.0.0`. The TG788vn v2 and DGA4130 combination was tested end to end. Device identity, bridge, uplink, radio interface, AP interface, band and channel are configurable. Other ABIs need a build against the matching SDK and hardware validation.

## Build and package

The example uses the OpenWrt Chaos Calmer 15.05.1 `brcm63xx/generic` SDK on x86-64 Linux. The target firmware needs the shared library versions supplied by the SDK, including `libcrypto.so.1.0.0` for this build. [OpenWrt archive](https://archive.openwrt.org/chaos_calmer/15.05.1/brcm63xx/generic/)

```sh
sdk=/path/to/extracted-sdk
toolchain=$(find "$sdk/staging_dir" -maxdepth 1 -name 'toolchain-mips*' | head -1)
export STAGING_DIR=$(find "$sdk/staging_dir" -maxdepth 1 -name 'target-mips*' | head -1)
make -C tools/easymesh \
  CC="$toolchain/bin/mips-openwrt-linux-uclibc-gcc" \
  LDFLAGS="-L$STAGING_DIR/usr/lib -Wl,-rpath-link,$STAGING_DIR/usr/lib" \
  STRIP=llvm-strip \
  PACKAGE="$PWD/decompressed/gui_file/usr/share/modgui/easymesh/easymesh-mips-be-uclibc.tar.gz" \
  package
```

Use a clean build directory when switching SDKs. Host tests use a C compiler, `pkg-config`, libcrypto development files, Python `cryptography`, and Lua.

For the ARM package, build on Linux with `arm-linux-gnueabi-gcc`. Extract
`libc6` and `libc6-dev` for armel version `2.24-11+deb9u4` into the same
temporary sysroot. Provide a local copy of the target firmware's
`libcrypto.so.1.0.0` as a link input. The package contains only the agent and
its service files. The generated binary uses the firmware loader
`/lib/ld-linux.so.3` and references glibc symbols through `GLIBC_2.17`.
[Debian glibc archive](https://archive.debian.org/debian/pool/main/g/glibc/)

```sh
tool=tools/easymesh
"$tool/build-armv7.sh" "$sysroot" "$target_libcrypto" "$tool/easymesh-agent"
make -C "$tool" -o easymesh-agent STRIP=arm-linux-gnueabi-strip \
  PACKAGE="$PWD/decompressed/gui_file/usr/share/modgui/easymesh/easymesh-armv7-glibc.tar.gz" \
  package
```

```sh
python3 -m unittest discover -s tools/easymesh -p test_wsc.py
lua tools/easymesh/test_apply.lua tools/easymesh/apply.lua
```

## Configure a device

After installing ModGUI, open the **EasyMesh** card to configure the
controller, Ethernet bridge and AP. The GUI installer selects the package,
checks the ABI and leaves existing installations in place. The card reports
the local agent process. Verify onboarding in the controller's topology. For a
standalone installation, extract the archive as root with
`tar -xzf easymesh-mips-be-uclibc.tar.gz -C /`. Preserve
`/etc/config/easymesh_agent` if upgrading. The default configuration leaves
the daemon inactive. If upgrading from the prototype, supply the new
`ap_iface`, `operating_class` and `tx_power` options.

Set the controller AL MAC to the source of its IEEE 1905 response. Confirm the active Ethernet port and AP belong to the selected bridge, and use the radio's current 20 MHz channel, operating class and regulatory power in dBm. The following interface names are from the lab router.

```sh
uci set easymesh_agent.agent.controller='<controller AL MAC>'
uci set easymesh_agent.agent.bridge='br-lan'
uci set easymesh_agent.agent.uplink='eth3'
uci set easymesh_agent.agent.ap_iface='wl0'
uci set easymesh_agent.agent.channel='11'
uci set easymesh_agent.agent.operating_class='81'
uci set easymesh_agent.agent.tx_power='20'
uci set easymesh_agent.agent.manufacturer='Technicolor'
uci set easymesh_agent.agent.enabled='1'
uci commit easymesh_agent
/etc/init.d/easymesh-agent start
logread -e easymesh-agent
```

`radio_iface` defaults to `ap_iface`; set it if the radio identifier comes from a distinct Linux interface. The model is taken from UCI or `/tmp/sysinfo/model` if available. Supported operating classes are 81 for 2.4 GHz and 115, 118, 121, 124 and 125 for 5 GHz. The daemon validates the channel/class pair, bridge membership and raw socket before transmitting. Channel selection reports the current channel and declines remote channel changes. The 5 GHz path is supported by the protocol implementation and still needs a live test.

Observation mode verifies the controller's WPA2 profile before making any Wi-Fi changes. Use a trusted Layer 2 network. WSC R1 protects the profile within the exchange and the pinned AL MAC filters frames. A station on the same segment can spoof that MAC.

Before enabling apply mode, save a private copy of the current wireless configuration and use Ethernet for management. On an access-point bridge, check that the upstream router is the only device providing LAN DHCP, DHCPv6 and router advertisements.

```sh
uci set easymesh_agent.agent.apply='1'
uci commit easymesh_agent
/etc/init.d/easymesh-agent restart
```

The bundled `technicolor-uci` backend resolves the `wifi-iface` section by name or `ifname`, then resolves the matching `wifi-ap` section. It requires an active AP, native `wireless.*` ubus APIs and the firmware's hostapd reload hooks. Missing or ambiguous mappings stop the service before writing. The helper verifies the live SSID and WPA2 mode/key after reload and restores the previous config if verification fails.

For another firmware layout, set `backend` to the absolute path of a compatible executable. The daemon invokes it with the runtime AP interface and bridge as arguments. Stdin contains an unsigned SSID length byte, an unsigned key length byte, the SSID bytes and the WPA2 key bytes, in that order. The executable must exit zero only after verifying the settings are active and must roll back a failed apply. The agent advertises the BSS only after success.

Selecting **Ethernet booster** in the EasyMesh card enables boot startup.
For a standalone installation, use `/etc/init.d/easymesh-agent enable` for boot. A successfully
applied profile persists after stopping or removing the daemon. Restore the
saved firmware configuration to return the AP to its original settings.

## Wireless backhaul

On a compatible platform, a separate backhaul STA can associate to a Multi-AP backhaul BSS, negotiate the Multi-AP information element and enter four-address mode before joining the LAN bridge. WPS can initially deliver the backhaul credentials. A single-radio repeater also needs concurrent STA/AP operation on the upstream channel. A separate backhaul radio avoids that shared-channel constraint. After association, the agent must learn the real upstream BSSID, report wireless media and link metrics, and handle reassociation. An ordinary STA connection or the presence of a WDS command alone gives too little evidence for this path. [Hostap Multi-AP documentation](https://android.googlesource.com/platform/external/wpa_supplicant_8/+/refs/heads/main/hostapd/README-MULTI-AP)

On the TG788vn v2, the driver lists WDS and DWDS and the ROM enumerates STA interfaces. The running firmware has no `wpa_supplicant`, no visible nl80211 PHY and no Wireless Extensions interface. The active driver returned `Unsupported` for `apsta` and `wet` queries, and DWDS was disabled. This leaves a possible vendor-specific Broadcom STA/DWDS path to investigate on spare hardware. Wireless EasyMesh backhaul remains unverified and this release enables Ethernet only.

A candidate with a Multi-AP-capable supplicant and four-address driver support should first pass association to a controller backhaul BSS. Next verify that the bridge forwards IEEE 1905 and ordinary traffic from a client MAC behind the STA. Keep the wired uplink out of the test bridge while bringing up a transparent wireless uplink to avoid a loop. With connectivity proven, add wireless transport reporting and reconnection handling to the agent.

See the [live validation notes](../../docs/easymesh-booster-validation-2026-11-28.md).

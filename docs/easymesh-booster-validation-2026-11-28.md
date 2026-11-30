# TG788vn v2 wired EasyMesh experiment

The [experimental daemon](../tools/easymesh) brought the TG788vn v2 to `ONBOARDED` on the DGA4130 with an Ethernet backhaul and one active 2.4 GHz BSS. The first round of tests used standalone probes and stopped at `ONBOARDING`. The DGA4130 continued to serve as controller throughout.

| Role | Device | Live firmware |
| --- | --- | --- |
| Controller | DGA4130 | ARMv7, Linux 4.1.52, native MultiAP 1.1.24 |
| Experimental agent | TG788vn v2 | VDNT-W, BMIPS4350 big-endian MIPS32, Chaos Calmer 15.05.1, Linux 3.4.11-rt19, uClibc 0.9.33.2 |

## Live daemon validation

- The dynamically linked big-endian MIPS build ran on the original uClibc firmware. It verified the WSC authenticator and encrypted configuration directly on the TG788vn v2. In observation mode the controller already identified the Ethernet backhaul.
- With application enabled, the helper committed the live profile and verified the operational SSID, WPA2 mode and key through the native ubus APIs. A subsequent Topology Notification prompted the DGA4130 to refresh its inventory. Two snapshots reported `ONBOARDED`, Ethernet, and one BSS on channel 11. The packet headers also showed capability reports, channel preference, a channel selection reply and repeated link metric responses.
- After each live apply test, the original wireless file was restored byte-for-byte and the original operational SSID, WPA2 mode and key were verified via ubus. The TG788vn v2 network and DHCP hashes matched. No live credentials are included here. Wi-Fi client association, roaming, throughput, cold boot and controller-driven profile changes after onboarding remain unverified.
- The staged four-file package passed a native procd test with the default inactive configuration, boot links, start, restart and stop in observation mode. A preliminary archive contained parent directory entries, which changed their owner to the build user's numeric UID during extraction. The seven affected directories were returned to `root:root`. The corrected archive lists only the four regular files, owned by `root:root`, and all test files and service links were removed from the device.

## Generic build validation

- The same MIPS build now takes bridge, Ethernet port, AP and radio names, device identity, operating class, channel and transmit power from configuration. The built-in wireless adapter resolves the Technicolor `wifi-iface` and `wifi-ap` sections at runtime. Its tests use a second naming layout and reject ambiguous mappings and mismatched bridge membership. A firmware with another wireless layout can supply an executable adapter.
- The generic MIPS32 big-endian/uClibc build repeated preflight, isolated UCI staging and a live apply on the original TG788vn v2. The DGA4130 again reported `ONBOARDED`, Ethernet backhaul and one BSS. The original AP settings and configuration hashes were restored. The generic build's 5 GHz WSC handling was tested on the host. Hardware validation remains specific to the TG788vn v2 at 2.4 GHz.
- The TG788vn v2 exposes WDS/DWDS capability via the Broadcom vendor driver. Its ROM script enumerates STA interfaces, while the running firmware provides neither a supplicant executable nor an nl80211 PHY or Wireless Extensions interface. The current `apsta` and `wet` queries were unsupported and DWDS was disabled. The kit still runs over Ethernet. The [wireless backhaul assessment](../tools/easymesh/README.md#wireless-backhaul) describes the separate STA/bridge proof needed for a port.

## Persistent installation on 2026-11-29

- The Extensions installer staged the bundled MIPS32 package, verified the
  loader against the running firmware and installed the agent disabled. The
  wireless, DHCP and network configuration hashes matched the pre-install
  versions. The GUI modal uses the same installer. It was checked in the Lua
  rendering test, without deploying the updated GUI on the lab router.
- The TG788vn v2 was then configured to apply its 2.4 GHz profile and start at
  boot. LAN IPv4 DHCP was already disabled. LAN RA, DHCPv6 and NDP were set to
  disabled. Bridge, addresses and routing were retained. The original wireless
  and DHCP files and a recovery script are in
  `/root/legacy-easymesh-backup-2026-11-29/` on the TG788vn v2.
- A full software reboot of the TG788vn v2 completed. By the first successful
  SSH check at 154 seconds of uptime, procd was running the agent and the
  DGA4130 reported `ONBOARDED`, Ethernet and one BSS. The boot log confirmed
  WSC application and the active AP matched the persisted WPA2 settings.
- Stop, remove, reinstall and start were also exercised. Reinstall preserved
  the agent, wireless, DHCP and network settings. The final state is running
  and enabled at boot, with the DGA4130 still connected. The source archive
  has 14,631 bytes. The daemon, adapter, init script and default configuration
  total 32,417 bytes before filesystem overhead. The offline prototype
  increased the compressed GUI module by 21,966 bytes. The release layout
  now provisions the matching runtime automatically during GUI installation.
  Power loss, wireless backhaul,
  client roaming and controller-driven profile updates remain unverified.

## EasyMesh dashboard and wireless follow-up

- The existing EasyMesh dashboard card now detects an installed Ethernet agent
  even when the native MultiAP stack is absent. On the TG788vn v2, the signed-in
  Cards view showed `Ethernet booster running`. Its setup modal showed the
  saved controller, bridge, uplink, AP and radio values. Saving an equivalent
  setup through the authenticated WebUI succeeded. The card reports the agent
  process; registration and topology are verified on the controller.
- Read-only checks on the TG788vn v2 identified Broadcom BCM6362 and a single
  configured AP. Only BSS slot 0 existed; the driver returned `Not Found` for
  slots 1 and 2. `dwds` was disabled, the WDS inventory was empty, and
  `apsta`, `wet` and `sup_wpa` queries on the active AP returned
  `Unsupported`. Those results describe the current AP context. They do not
  establish whether a separately provisioned vendor STA can use DWDS.
- The DGA4130 had active fronthaul profiles and its dedicated backhaul-only
  credential disabled. No wireless association or four-address forwarding was
  established. A wireless lab test needs a dedicated active backhaul BSS and
  a candidate STA with independent recovery access. It must demonstrate
  four-address traffic for a second client MAC and IEEE 1905 over the air,
  with no parallel Ethernet path on the test bridge.
- The Broadcom `bss` iovar accepted an STA creation request for unused
  slot 1 and exposed `wl0_1`, while the primary AP stayed up. Both
  interfaces reported AP mode, and `ap 0` on the secondary interface
  returned `Not STA`. With the primary radio temporarily down and no
  associated clients, `ap 0` on the primary also returned `Not STA`.
  The original operational WPA2 profile was verified after restoring the
  radio, all three saved configuration hashes matched, and the Ethernet
  agent kept the same PID. The controller answered ICMP during testing,
  while its SSH port refused the connection.
- The authenticated Extensions list now presents the installed add-on as
  `EasyMesh`, with the standard EasyMesh dashboard card serving its setup.

The probe used Broadcom's published BSS operation and verified the actual
interface role independently. [Broadcom driver reference](https://android.googlesource.com/kernel/amlogic-tv-modules/dhd-driver/+/848138121a6d66498c71dde25d5c6adb34385126/bcmdhd.100.10.315.x/wl_cfg80211.c)

## TG788vn v2 service rename

The TG788vn v2 now runs `easymesh-agent` at boot
with the existing settings copied to `/etc/config/easymesh_agent`. The GUI
reports the renamed service active, and the DGA4130 reported `ONBOARDED`
over Ethernet with one BSS. Wi-Fi, DHCP and network configuration matched
their pre-migration hashes. The previous files were moved out of the active
filesystem to the private backup at `/root/easymesh-migration.XS2yON`.
The production code now checks only the canonical runtime and configuration.

## ARMv7 fallback validation

The VBNTJ gateway runs Homeware 18.3.n on Linux
4.1.38, little-endian ARMv7 with soft-float glibc 2.24 and
`libcrypto.so.1.0.0`. Live and ROM inspection found no native MultiAP
stack. The separate 15,302-byte ARM package runs with the original loader
and crypto library. The GUI installer selects it from the device's ELF
ABI; the earlier 14,631-byte MIPS package stays available.

A temporary run on the Ethernet bridge using `eth4` completed discovery and
verified the DGA4130's WSC profile in observation mode. Captured IEEE 1905
headers also showed topology and Ethernet link-metric responses from the
agent. The controller's SSH port was unavailable. The local `wl0` radio
reported down and the `wireless.ssid` and `wireless.accesspoint.security`
ubus objects were absent, so the AP backend correctly rejected apply mode.
Network, wireless and DHCP configuration hashes matched before and after
the temporary test. This verifies the ARM runtime and wired onboarding
exchange. A managed BSS on this firmware is pending an operational AP
and compatible runtime adapter.

## Standalone probe results

- The TG788vn v2 ROM and installed packages lack a native MultiAP or IEEE 1905 service. Its Broadcom `wl` 7.14 driver exposes a single active 2.4 GHz AP. Its `eth3` link is 100 Mbit/s full duplex and is already a member of `br-lan`.
- A temporary static MIPS binary sent IEEE 1905 AP Autoconfiguration Search on `br-lan`. The DGA4130 returned a matching unicast message ID and advertised the controller service for each of the two band probes. The 5 GHz search tested the controller response only. The TG788vn v2 enrolled its 2.4 GHz radio.
- A WSC M1 with the actual radio identifier received a matching M2. The host verifier checked the enrollee nonce, M2 authenticator and Key Wrap Authenticator. It found one WPA2-Personal/AES fronthaul profile with SSID and network key fields. The verifier did not print the credentials or send them to UCI. This is WSC integrity verification within the lab exchange.
- The controller initially reported the experimental AL MAC as `ONBOARDING` with no parent. It sent Topology Query, Link Metric Query and Multi-AP Policy Config. During a short-lived responder test, a Topology Response without managed BSSes was sufficient for the inventory to show the DGA4130 as parent. The backhaul type was `Unknown` and the node remained `ONBOARDING`. An AP Capability Query was not observed in that run.
- An on-device test passed for `RAND_bytes`, SHA-256 and AES-128-CBC through the firmware's `libcrypto.so.1.0.0`. The installed `openssl` command itself failed to resolve `COMP_zlib_cleanup`. On the host, LLVM could inspect the ROM library's dynamic exports but failed to link them directly. The test executable used a link-only import stub and loaded the real firmware library at runtime.
- A native UCI commit and readback of a synthetic SSID and WPA2 key passed on a private copy of the firmware wireless configuration. The active Broadcom layout uses `wl0` for the LAN SSID and `ap0` for security. No driver reload was performed.

After the temporary processes exited, the MIPS entry aged out of the controller inventory. The DGA4130 local agent still reported `Connected`. Both devices remained reachable by SSH, all pre-test network, wireless, DHCP and MultiAP configuration hashes matched, and the temporary probe files had been removed from both devices.

## Compatibility limits

The experimental daemon uses the TG788vn v2 Broadcom radio layout. It handles wired onboarding independently of the standard GUI setup, which still requires the native firmware service. The TG788vn v2 IPv4 LAN DHCP server was disabled, while UCI still set LAN DHCPv6 and RA to `server` with `odhcpd` running. The temporary test left those settings intact. They must be reviewed before leaving it in service as a booster on a segment with another router.

The iopsys sources include a Broadcom HAL, which is a candidate for porting. Its current agent expects `wifimngr` objects under `wifi.*`, IEEE 1905 ubus objects and full libnl. This firmware exposes Technicolor `wireless.*` objects, has libnl-tiny and has no running `wifimngr`. This was a source and ABI review, with no on-device build of the complete iopsys stack. [iopsys map-agent](https://dev.iopsys.eu/multi-ap/map-agent) · [iopsys IEEE 1905](https://dev.iopsys.eu/multi-ap/ieee1905) · [iopsys Broadcom HAL](https://dev.iopsys.eu/hal/libwifi)

## Repeat discovery and WSC

Use the two files under [`scripts/diagnostics/easymesh-mips`](../scripts/diagnostics/easymesh-mips). Build the sender on the host with LLVM's MIPS backend and LLD. Python needs `cryptography` for M2 verification. Set `agent_mac` to the address of `br-lan`, `radio_mac` to the address of `wl0`, and `controller_mac` to the source address of the controller's discovery response. Run the discovery frames first if the controller address is unknown.

```sh
umask 077
lab=$(mktemp -d)
probe=scripts/diagnostics/easymesh-mips
clang --target=mips-linux-gnu -march=mips32 -mabi=o32 -mno-abicalls \
    -fno-pic -fno-builtin -G0 -O2 -ffreestanding -Wall -Wextra -Werror \
    -c "$probe/send.c" -o "$lab/send.o"
ld.lld -m elf32btsmip -static -e _start "$lab/send.o" -o "$lab/send"
python3 "$probe/wsc.py" discover "$lab" "$agent_mac"
python3 "$probe/wsc.py" generate "$lab" "$agent_mac" "$radio_mac" "$controller_mac"
```

Copy the sender and frame files to a private temporary directory on the MIPS device. Keep `dh.private` on the host. From a separate SSH session, capture `ether proto 0x893a and ether host <agent MAC>` with `tcpdump -p -l -e -n -xx -i br-lan` and save the text output in the private host directory. Send each frame once as root on the MIPS device from the temporary directory.

```sh
idx=$(cat /sys/class/net/br-lan/ifindex)
./send "$idx" < search-0.frame
./send "$idx" < search-1.frame
./send "$idx" < m1.frame
```

Compare each discovery response message ID to the value printed by the generator. Verify WSC on the host and then remove the temporary directories on both systems. Keep the capture and ephemeral private key private throughout the experiment.

```sh
python3 "$probe/wsc.py" verify "$lab" "$agent_mac" "$radio_mac" "$controller_mac" "$lab/capture.log"
```

The framing and WSC behavior were cross-checked against [prplMesh-old at `986fdc2`](https://github.com/prplfoundation/prplMesh-old/tree/986fdc2acd19d5bec17f963e14a48f9abde2345d).

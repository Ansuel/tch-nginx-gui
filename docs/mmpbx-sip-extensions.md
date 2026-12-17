# SIP extensions (mmpbx)

The GUI can add SIP extensions to the modem telephony stack. A SIP client, such as a softphone or an app, registers directly on the modem and behaves like another phone on the line. It can receive calls from the operator line and call the FXS phones.

## How it works

The mod ships the Technicolor `mmpbxrvsipdev` plugin from firmware 16.3, converted to load on firmware 19.4, and a `libcapn.so.1` stub. The universal GUI archive includes the files under `/usr/share/modgui/mmpbxrvsipdev/`. On MIPS, the installer removes this ARM payload after extraction. The archive itself is unchanged. Their origin and build are in [`tools/mmpbxrvsipdev/README.md`](../tools/mmpbxrvsipdev/README.md).

## Supported devices

The feature is tested only on a DGA4132 with firmware 19.4.0969.

Other models and firmware builds can still be enabled. The page warns when it cannot identify the tested combination, including when the operator uses a custom version string. The SIP Device page shows the switch only when all of these are true. Otherwise it shows that the feature is not supported.

- The bundled ARM plugin is present.
- The kernel is `4.1.52*`.
- `/usr/lib/librv_b2b.so`, `/usr/lib/librv_sips.so` and `/usr/lib/librv_sip.so` exist.
- The firmware does not ship its own `/rom/usr/lib/mmpbx/libmmpbxrvsipdev.so`.

When you turn the switch on, `mmpbxSipdevApply.sh` checks these again. It also checks two more conditions. If one fails, the script logs the reason and sets the switch back to off.

- `uname -m` is `armv7l`.
- `/usr/lib/libcapn.so.1` is absent or identical to the shipped stub.

## Enable and disable

Use the switch on the Telephony, SIP Device page (`modgui.var.mmpbx_sipdev`).

- Enable installs the plugin, the stub and a default `/etc/config/mmpbxrvsipdev`, then restarts `mmpbxd`. The script first waits until `mmpbx` leaves the running state, then for up to 160 seconds for the plugin to register and for `mmpbx` to run again. If it does not, the script removes the plugin and restarts `mmpbxd` again, so the modem returns to its previous state, and the switch goes back to off. After a successful check, the script keeps a private copy of the configuration in `/etc/modgui-mmpbxrvsipdev.good`.
- Disable moves the extension configuration to `/etc/modgui-mmpbxrvsipdev.config`, removes the extensions from the `mmpbx` configuration (the devices, their outgoing maps, and their entries in every incoming and internal map), removes the plugin and the `libcapn.so.1` stub when it is identical to the shipped one, and restarts `mmpbxd`. A rollback after a failed check does the same.
- A later enable restores the saved configuration and writes the extension devices and their default outgoing maps again. It does not restore the entries in incoming and internal maps: tick them again on the In/Out Mapping and Internal Calls pages.
- A GUI update brings a new plugin file, but the modem loads it only at the next enable or the next extension save.

The commit rules start `mmpbxSipdevApply.sh` detached with `start-stop-daemon -S -b`. The transformer stops an action that runs longer than 30 seconds, and a restart with a health check takes longer. The script takes one lock (`/var/lock/mmpbx_sipdev.lock`) for the `state` and `sync` actions, so two actions never run at the same time. A second action waits until the first one ends.

Warning: every enable, disable and extension change restarts `mmpbxd`. The phone line can be down for up to 3 minutes. Do not change extensions during a call.

## Add an extension

1. Enable the switch on the SIP Device page.
2. Add a row in the extension table: user name, URI, name, password and enabled. An empty password field on edit keeps the stored password.
3. Save. The script adds the extension to `mmpbx` and restarts `mmpbxd`. It also adds a default outgoing map on the first `sip_profile_*`. When no `sip_profile_*` exists, the script logs this and adds no outgoing map. The script runs the same check as for enable. If the check fails, the script restores the last good extension configuration and the private copy of `mmpbx` taken just before updating the maps. If another save changed `mmpbx` during the restart, the script keeps the newer maps instead. It then reconciles the device references with Lua UCI and restarts `mmpbxd`. The temporary copy is removed when the script exits. If that fails too, or if no good configuration exists, the script rolls back like a failed enable. The extension name is required.
4. Register the SIP client with the modem LAN address, the registrar port, the user name and the password. The server settings (port, domain, TCP support and keepalives) are on the same page. The trace level goes from 0 to 4 and defaults to 2. Levels 3 and 4 write every SIP message to the system log, so use them only to debug.
5. On the Incoming Maps table of the In/Out Mapping page, add the extension to the incoming map of a profile if it must ring on incoming calls.

The Internal Calls tab sets the numbers that ring or call devices inside the modem, including SIP extensions. The tab lists the internal profiles that `mmpbx` knows. It adds a profile but does not delete one: disable the profile and clear its rings instead. "Calls from" empty means the profile has no internal map. A new number gets an incoming map (empty when no ring is ticked) and the same services as a reference profile: the lowest listed profile that has an internal map. The mapping adds it to the multi-profile service lists that hold the reference profile (for example CLIP, CLIR and HOLD). Per-profile services, such as DND, are not copied.

Save is atomic. The page sends the whole form in one request to the `rpc.mmpbx.internalcalls` mapping, and the transformer writes `mmpbx` and `mmpbxinternalnet` in one transaction. If any write fails, the mapping reverts both configs, the transformer drops the queued restart and the page shows an error. The page applies (one `mmpbxd` restart) only after a successful save, and an unchanged save restarts nothing. The mapping file is `usr/share/transformer/mappings/rpc/mmpbx.internalcalls.map`. After a manual install of that file, restart the transformer (`/etc/init.d/transformer restart`) so it loads the new mapping. A normal GUI update restarts it.

## Limits

- At most 10 extensions (`sip_dev_0` to `sip_dev_9`).
- Push notifications and the T-Voice APN are not supported: the stub `libcapn` always fails. A client that needs a push wake-up must stay registered.
- Incoming calls to a SIP extension and internal calls from a SIP extension to an FXS phone work. Internal calls from an FXS phone to a SIP extension are not tested.

## Clients behind another router (NAT)

Enable TCP support on the SIP Device page and use SIP over TCP in the client. Large INVITE messages over UDP can be fragmented and lost between the routers. SIP over TCP avoids this.

/* Stub for libcapn 1.x (Apple push) used by the 16.3 libmmpbxrvsipdev.so plugin.
 * Push is not needed: every call fails with APN_ERROR (1) and touches no argument.
 * Also maps the 16.3 name mmSdpPayloadGetId to its 19.4 name mmSdpPayloadGetPayloadType
 * (same shape: init check returns 3, NULL check, stores the value through the 2nd arg). */
#define APN_ERROR 1
int apn_init(void) { return APN_ERROR; }
int apn_connect(void) { return APN_ERROR; }
int apn_set_mode(void) { return APN_ERROR; }
int apn_send(void) { return APN_ERROR; }
void apn_free(void) {}
int apn_payload_init(void) { return APN_ERROR; }
int apn_payload_add_token(void) { return APN_ERROR; }
int apn_payload_set_body(void) { return APN_ERROR; }
int apn_payload_set_expiry(void) { return APN_ERROR; }
int apn_payload_set_priority(void) { return APN_ERROR; }
int apn_payload_add_custom_property_integer(void) { return APN_ERROR; }
int apn_payload_add_custom_property_string(void) { return APN_ERROR; }
void apn_payload_free(void) {}
int apn_error_code(void) { return 0; }
const char *apn_error_message(void) { return "push notifications disabled"; }
int apn_error_invalid_token(void) { return 0; }
void apn_error_free(void) {}

int mmSdpPayloadGetPayloadType(void *payload, int *type);
int mmSdpPayloadGetId(void *payload, int *type) { return mmSdpPayloadGetPayloadType(payload, type); }

/* Layout shims for the 16.3 plugin on the 19.4 core.
 * tools/mmpbxrvsipdev/patch_plugin.py renames the plugin imports mm* -> sh*, so the plugin calls these
 * with 16.3-layout structs; they convert to the 19.4 layout and call the real 19.4 function. */
#include <stdint.h>
#include <string.h>
typedef uint32_t w;
int mmDevInitialiseDeviceConfig(w *cfg60);                 /* 19.4 mmDevConfig: 0x60 bytes */
int mmDevConstruct(w *cfg60, w asyncCtx, w *outDev);
int mmConnRtcpConstruct(w conn, w *cfg30, w cookie, w *outConn);  /* 19.4 mmConnRtcpConfig: 0x30 bytes */

/* 16.3 words 0..20 -> 19.4 words: 0..7 same, 8..16 -> 9..17, 17..20 -> 19..22.
 * 19.4 words 8 (trace byte), 18 (CharacterReceived) and 23 (untouchable byte) are new. */
static void up(const w *o, w *n) {
    memcpy(n, o, 8 * 4);
    memcpy(n + 9, o + 8, 9 * 4);
    memcpy(n + 19, o + 17, 4 * 4);
}
static void down(const w *n, w *o) {
    memcpy(o, n, 8 * 4);
    memcpy(o + 8, n + 9, 9 * 4);
    memcpy(o + 17, n + 19, 4 * 4);
}
int shDevInitialiseDeviceConfig(w *old54) {        /* never writes past 0x54 */
    w n[24];
    if (!old54) return mmDevInitialiseDeviceConfig(0);   /* same error path as the real one */
    int rc = mmDevInitialiseDeviceConfig(n);
    if (rc == 0) down(n, old54);
    return rc;
}
int shDevConstruct(w *old54, w asyncCtx, w *outDev) {
    w n[24];
    if (!old54) return mmDevConstruct(0, asyncCtx, outDev);
    mmDevInitialiseDeviceConfig(n);                  /* 19.4 defaults for the new fields */
    up(old54, n);
    return mmDevConstruct(n, asyncCtx, outDev);      /* copies strings and callbacks: stack temp is safe */
}
int shConnRtcpConstruct(w conn, w *old2c, w cookie, w *outConn) {
    w n[12];
    if (!old2c) return mmConnRtcpConstruct(conn, 0, cookie, outConn);
    memcpy(n, old2c, 5 * 4);                         /* words 0..4 */
    n[5] = 1;                                        /* keep stats: the value 19.4 sipnet passes */
    memcpy(n + 6, old2c + 5, 6 * 4);                 /* words 5..10 -> 6..11 */
    return mmConnRtcpConstruct(conn, n, cookie, outConn);
}

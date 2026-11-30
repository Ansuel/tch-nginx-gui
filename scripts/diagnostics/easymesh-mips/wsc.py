"""Generate EasyMesh R1 discovery and WSC frames and verify WSC M2 offline."""
import argparse
import hashlib
import hmac
import os
import re
import secrets
import struct
import sys
import uuid
from pathlib import Path

DH_PRIME = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
    "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
    "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3D"
    "C2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D"
    "670C354E4ABC9804F1746C08CA237327FFFFFFFFFFFFFFFF", 16
)
MULTICAST = bytes.fromhex("0180c2000013")
ETHERTYPE = bytes.fromhex("893a")


def mac_address(value):
    if not re.fullmatch(r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}", value):
        raise argparse.ArgumentTypeError("expected a colon-delimited MAC address")
    address = bytes.fromhex(value.replace(":", ""))
    if address[0] & 1 or not any(address):
        raise argparse.ArgumentTypeError("expected a nonzero unicast MAC address")
    return address


def cmdu(destination, source, kind, message_id, flags, items):
    header = struct.pack("!BBHHBB", 0, 0, kind, message_id, 0, flags)
    frame = destination + source + ETHERTYPE + header + pack_items([*items, (0, b"")], "!BH")
    return frame.ljust(60, b"\0")


def write_private(path, data):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)


def discover(directory, agent):
    first_id = secrets.randbelow(65535)
    for band in (0, 1):
        message_id = first_id + band
        frame = cmdu(MULTICAST, agent, 7, message_id, 0xc0, [
            (1, agent),
            (13, b"\x00"),
            (14, bytes([band])),
            (0x80, b"\x01\x01"),
            (0x81, b"\x01\x00"),
        ])
        write_private(directory / f"search-{band}.frame", frame)
        print(f"Band {band}, expected response message ID 0x{message_id:04x}")


def pack_items(items, header):
    return b"".join(struct.pack(header, kind, len(value)) + value for kind, value in items)


def unpack_items(data, header):
    header_size = struct.calcsize(header)
    while len(data) >= header_size:
        kind, size = struct.unpack_from(header, data)
        if len(data) < header_size + size:
            raise ValueError("Truncated attribute")
        yield kind, data[header_size:header_size + size]
        data = data[header_size + size:]
        if kind == 0 and header == "!BH":
            return
    if data:
        raise ValueError("Truncated attribute header")


def generate(directory, agent, radio, controller):
    private = secrets.randbelow(DH_PRIME - 3) + 2
    m1 = pack_items([
        (0x104a, b"\x10"),
        (0x1022, b"\x04"),
        (0x1047, uuid.uuid4().bytes),
        (0x1020, agent),
        (0x101a, secrets.token_bytes(16)),
        (0x1032, pow(2, private, DH_PRIME).to_bytes(192, "big")),
        (0x1004, b"\x00\x21"),
        (0x1010, b"\x00\x09"),
        (0x100d, b"\x01"),
        (0x1008, b"\x06\x80"),
        (0x1044, b"\x01"),
        (0x1021, b"Technicolor"),
        (0x1023, b"TG788vn v2"),
        (0x1024, b"VDNT-W"),
        (0x1042, b"lab-test"),
        (0x1054, bytes.fromhex("00060050f2000001")),
        (0x1011, b"TG788vn v2 PoC"),
        (0x103c, b"\x01"),
        (0x1002, b"\x00\x00"),
        (0x1012, b"\x00\x04"),
        (0x1009, b"\x00\x00"),
        (0x102d, bytes.fromhex("80000001")),
        (0x1049, bytes.fromhex("00372a000120")),
    ], "!HH")
    # One BSS on operating class 81 (2.4 GHz), up to 20 dBm.
    radio_capabilities = radio + bytes((1, 1, 81, 20, 0))
    frame = cmdu(controller, agent, 9, secrets.randbits(16), 0x80, [
        (0x85, radio_capabilities),
        (0x11, m1),
    ])
    write_private(directory / "m1.frame", frame)
    write_private(directory / "dh.private", private.to_bytes(192, "big"))


def check_m2(m1, m2, private, agent):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    enquiry = dict(unpack_items(m1, "!HH"))
    reply = dict(unpack_items(m2, "!HH"))
    if reply[0x1022] != b"\x05" or reply[0x101a] != enquiry[0x101a]:
        raise ValueError("Incorrect WSC type or enrollee nonce")
    public = int.from_bytes(reply[0x1032], "big")
    if not 2 <= public <= DH_PRIME - 2 or len(reply[0x1039]) != 16:
        raise ValueError("Invalid registrar key or nonce")
    if pow(public, (DH_PRIME - 1) // 2, DH_PRIME) != 1:
        raise ValueError("Invalid registrar DH subgroup")
    shared = pow(public, private, DH_PRIME)
    for byte_length in (192, (shared.bit_length() + 7) // 8):
        dhkey = hashlib.sha256(shared.to_bytes(byte_length, "big")).digest()
        kdk = hmac.digest(dhkey, enquiry[0x101a] + agent + reply[0x1039], "sha256")
        keys = b"".join(
            hmac.digest(kdk, struct.pack("!I", index)
                        + b"Wi-Fi Easy and Secure Key Derivation" + struct.pack("!I", 640), "sha256")
            for index in (1, 2)
        )
        authkey, wrapkey = keys[:32], keys[32:48]
        if m2[-12:-8] == bytes.fromhex("10050008") and hmac.compare_digest(
            reply[0x1005], hmac.digest(authkey, m1 + m2[:-12], "sha256")[:8]
        ):
            break
    else:
        raise ValueError("WSC M2 authenticator mismatch")

    encrypted = reply[0x1018]
    if len(encrypted) < 32 or len(encrypted) % 16:
        raise ValueError("Invalid encrypted settings length")
    context = Cipher(algorithms.AES(wrapkey), modes.CBC(encrypted[:16])).decryptor()
    clear = context.update(encrypted[16:]) + context.finalize()
    padding = clear[-1]
    if not 1 <= padding <= 16 or clear[-padding:] != bytes([padding]) * padding:
        raise ValueError("Invalid WSC encrypted settings padding")
    clear = clear[:-padding]
    settings = dict(unpack_items(clear, "!HH"))
    if clear[-12:-8] != bytes.fromhex("101e0008") or not hmac.compare_digest(
        settings[0x101e], hmac.digest(authkey, clear[:-12], "sha256")[:8]
    ):
        raise ValueError("WSC Key Wrap Authenticator mismatch")

    extension = settings.get(0x1049, b"")
    print("M2 authenticator and encrypted settings integrity verified")
    print("SSID field present:", bool(settings.get(0x1045)))
    print("Network key field present:", bool(settings.get(0x1027)))
    print("WPA2-Personal/AES:", (settings.get(0x1003), settings.get(0x100f)) == (b"\x00\x20", b"\x00\x08"))
    if extension.startswith(bytes.fromhex("00372a")):
        vendor_items = dict(unpack_items(extension[3:], "!BB"))
        flags = int.from_bytes(vendor_items.get(6, b""), "big")
        print("Fronthaul:", bool(flags & 0x20), "Backhaul:", bool(flags & 0x40), "Teardown:", bool(flags & 0x10))


def verify(directory, capture, agent, radio, controller):
    m1 = dict(unpack_items((directory / "m1.frame").read_bytes()[22:], "!BH"))[0x11]
    private = int.from_bytes((directory / "dh.private").read_bytes(), "big")
    packet = bytearray()
    responses = []
    for line in capture.read_text().splitlines():
        match = re.match(r"\s*0x([0-9a-f]+):\s+(.+)$", line)
        if not match:
            continue
        offset, words = match.groups()
        offset = int(offset, 16)
        if offset == 0:
            if packet:
                responses.append(bytes(packet))
            packet.clear()
        if offset != len(packet):
            raise ValueError("Incomplete tcpdump hex output")
        packet.extend(bytes.fromhex(words))
    if packet:
        responses.append(bytes(packet))
    verified = 0
    for frame in responses:
        if not frame.startswith(agent + controller + ETHERTYPE + bytes.fromhex("00000009")):
            continue
        if frame[20] or frame[21] != 0x80:
            raise ValueError("Unexpected WSC fragmentation")
        items = list(unpack_items(frame[22:], "!BH"))
        if dict(items).get(0x82) != radio:
            raise ValueError("WSC response radio identifier mismatch")
        for kind, m2 in items:
            if kind == 0x11:
                check_m2(m1, m2, private, agent)
                verified += 1
    print("M2 profiles verified:", verified)
    return 0 if verified else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    for mode, description in (
        ("discover", "build two AP Autoconfiguration Search frames"),
        ("generate", "build one WSC M1 and retain its ephemeral private key"),
        ("verify", "validate the returned WSC M2 without printing credentials"),
    ):
        command = commands.add_parser(mode, help=description)
        command.add_argument("directory", type=Path, help="an existing private directory")
        command.add_argument("agent", type=mac_address, help="bridge/AL MAC of the MIPS device")
        if mode != "discover":
            command.add_argument("radio", type=mac_address, help="2.4 GHz radio MAC")
            command.add_argument("controller", type=mac_address, help="AL MAC of the controller")
        if mode == "verify":
            command.add_argument("capture", type=Path, help="text capture from tcpdump -xx")

    args = parser.parse_args()
    if not args.directory.is_dir() or args.directory.stat().st_mode & 0o077:
        parser.error("directory must exist and have private permissions")
    if args.mode == "discover":
        discover(args.directory, args.agent)
    elif args.mode == "generate":
        generate(args.directory, args.agent, args.radio, args.controller)
    else:
        return verify(args.directory, args.capture, args.agent, args.radio, args.controller)
    return 0


if __name__ == "__main__":
    sys.exit(main())

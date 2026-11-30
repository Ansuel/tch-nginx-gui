"""Host-side interoperability checks with synthetic WSC credentials."""
import ctypes
import hashlib
import hmac
import shlex
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


AGENT = bytes.fromhex("c4ea1de2f9e2")
PRIME = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
    "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7E"
    "DEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
    "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
    "9ED529077096966D670C354E4ABC9804F1746C08CA237327FFFFFFFFFFFFFFFF", 16
)


class Buffer(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 1514), ("length", ctypes.c_size_t)]


class Enrolment(ctypes.Structure):
    _fields_ = [
        ("private_key", ctypes.c_void_p),
        ("m1", Buffer),
        ("nonce", ctypes.c_ubyte * 16),
    ]


class WifiProfile(ctypes.Structure):
    _fields_ = [
        ("ssid", ctypes.c_ubyte * 32),
        ("key", ctypes.c_ubyte * 64),
        ("ssid_length", ctypes.c_size_t),
        ("key_length", ctypes.c_size_t),
    ]


class WscIdentity(ctypes.Structure):
    _fields_ = [
        ("manufacturer", ctypes.c_char_p),
        ("model", ctypes.c_char_p),
        ("rf_band", ctypes.c_ubyte),
    ]


def attribute(kind, value):
    return struct.pack("!HH", kind, len(value)) + value


def find_attributes(data):
    while data:
        kind, size = struct.unpack_from("!HH", data)
        yield kind, data[4:4 + size]
        data = data[4 + size:]


def m2(exchange, flags=0x20, key=b"SyntheticWscKey2026", valid_wrap=True):
    request = bytes(exchange.m1.bytes[:exchange.m1.length])
    attributes = dict(find_attributes(request))
    enrollee_nonce = attributes[0x101A]
    enrollee_public = int.from_bytes(attributes[0x1032], "big")
    registrar_private = 123456789123456789
    registrar_public = pow(2, registrar_private, PRIME).to_bytes(192, "big")
    registrar_nonce = bytes(range(16))
    secret = pow(enrollee_public, registrar_private, PRIME).to_bytes(192, "big")
    dhkey = hashlib.sha256(secret).digest()
    kdk = hmac.digest(dhkey, enrollee_nonce + AGENT + registrar_nonce, "sha256")
    keys = b"".join(
        hmac.digest(kdk, struct.pack("!I", index)
                    + b"Wi-Fi Easy and Secure Key Derivation" + struct.pack("!I", 640), "sha256")
        for index in (1, 2)
    )
    settings = b"".join([
        attribute(0x1003, b"\x00\x20"),
        attribute(0x100F, b"\x00\x08"),
        attribute(0x1045, b"EasyMesh lab"),
        attribute(0x1027, key),
        attribute(0x1049, bytes.fromhex("00372a0601") + bytes([flags])),
    ])
    wrap = hmac.digest(keys[:32], settings, "sha256")[:8] if valid_wrap else bytes(8)
    settings += attribute(0x101E, wrap)
    pad = 16 - (len(settings) % 16)
    settings += bytes([pad]) * pad
    iv = bytes(range(16, 32))
    encryptor = Cipher(algorithms.AES(keys[32:48]), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(settings) + encryptor.finalize()
    reply = b"".join([
        attribute(0x1022, b"\x05"),
        attribute(0x101A, enrollee_nonce),
        attribute(0x1039, registrar_nonce),
        attribute(0x1032, registrar_public),
        attribute(0x1018, iv + ciphertext),
    ])
    return reply + attribute(0x1005, hmac.digest(keys[:32], request + reply, "sha256")[:8])


class WscTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        library = str(Path(temp.name) / "libwsc-test.so")
        flags = shlex.split(subprocess.check_output(
            ["pkg-config", "--libs", "libcrypto"], text=True
        ))
        subprocess.run(
            ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
             "-o", library, str(Path(__file__).with_name("wsc.c")), *flags],
            check=True,
        )
        cls.wsc = ctypes.CDLL(library)
        cls.wsc.wsc_start.argtypes = [ctypes.POINTER(Enrolment), ctypes.c_char_p, ctypes.POINTER(WscIdentity)]
        cls.wsc.wsc_start.restype = ctypes.c_bool
        cls.wsc.wsc_clear.argtypes = [ctypes.POINTER(Enrolment)]
        cls.wsc.wsc_clear.restype = None
        cls.wsc.wsc_verify.argtypes = [
            ctypes.POINTER(Enrolment), ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_size_t, ctypes.POINTER(WifiProfile),
        ]
        cls.wsc.wsc_verify.restype = ctypes.c_bool

    def setUp(self):
        self.exchange = Enrolment()
        self.addCleanup(self.wsc.wsc_clear, ctypes.byref(self.exchange))
        self.start()

    def start(self, band=1):
        identity = WscIdentity(b"Example vendor", b"Example router", band)
        self.assertTrue(self.wsc.wsc_start(ctypes.byref(self.exchange), AGENT, ctypes.byref(identity)))

    def verify(self, reply, profile):
        return self.wsc.wsc_verify(
            ctypes.byref(self.exchange), AGENT, reply, len(reply), ctypes.byref(profile)
        )

    def test_valid_profile_and_replay_with_new_exchange(self):
        reply = m2(self.exchange)
        profile = WifiProfile()
        self.assertTrue(self.verify(reply, profile))
        self.assertEqual(bytes(profile.ssid[:profile.ssid_length]), b"EasyMesh lab")
        self.assertEqual(bytes(profile.key[:profile.key_length]), b"SyntheticWscKey2026")
        self.start()
        self.assertFalse(self.verify(reply, WifiProfile()))

    def test_identity_and_band_come_from_configuration(self):
        self.start(2)
        request = bytes(self.exchange.m1.bytes[:self.exchange.m1.length])
        attrs = dict(find_attributes(request))
        self.assertEqual(attrs[0x1021], b"Example vendor")
        self.assertEqual(attrs[0x1023], b"Example router")
        self.assertEqual(attrs[0x103C], b"\x02")

    def test_rejects_tampered_and_unsupported_profiles(self):
        valid = m2(self.exchange)
        for reply in (valid[:-1], valid[:-1] + bytes([valid[-1] ^ 1]),
                      m2(self.exchange, valid_wrap=False), m2(self.exchange, flags=0x40),
                      m2(self.exchange, key=b"string\nwith-control")):
            with self.subTest(length=len(reply)):
                profile = WifiProfile()
                self.assertFalse(self.verify(reply, profile))
                self.assertEqual(profile.key_length, 0)

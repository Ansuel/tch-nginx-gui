import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = ROOT / "decompressed/gui_file/usr/share/modgui/mmpbxrvsipdev"
PLUGIN = PAYLOAD / "libmmpbxrvsipdev.so"
SHIM = PAYLOAD / "libcapn.so.1"
PATCHER = ROOT / "tools/mmpbxrvsipdev/patch_plugin.py"


class MmpbxSipdevPayloadTests(unittest.TestCase):
    def test_installer_prunes_only_bundled_files_on_mips(self):
        installer = ROOT / "decompressed/gui_file/etc/modgui_scripts/99_postreq.sh"
        source = installer.read_text()
        self.assertIn("\nprune_sipdev_payload\n", source)
        helper = source[source.index("prune_sipdev_payload()"):source.index("start_stop_nginx()")]
        helper = helper.replace("/usr/share/modgui/mmpbxrvsipdev", '"$TEST_PAYLOAD"')
        for arch in ("armv7l", "mips", "mipsel"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as tmp:
                payload = Path(tmp) / "payload"
                payload.mkdir()
                bundled = {p.name for p in PAYLOAD.iterdir()}
                for name in bundled | {"unrelated"}:
                    (payload / name).touch()
                script = 'uname() { echo "$ARCH"; }\n' + helper + "prune_sipdev_payload"
                subprocess.run(["sh", "-c", script], check=True,
                               env=dict(os.environ, ARCH=arch, TEST_PAYLOAD=str(payload)))
                expected = bundled if arch == "armv7l" else set()
                self.assertEqual({p.name for p in payload.iterdir()}, expected | {"unrelated"})

    def test_payload_checksums_match(self):
        lines = (PAYLOAD / "SHA256SUMS").read_text().splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            digest, name = line.split("  ", 1)
            actual = hashlib.sha256((PAYLOAD / name).read_bytes()).hexdigest()
            self.assertEqual(digest, actual, name)

    def test_payload_is_arm_soft_float_shared_object(self):
        for path in (PLUGIN, SHIM):
            header = path.read_bytes()[:52]
            self.assertEqual(header[:4], b"\x7fELF", path.name)
            self.assertEqual(header[4], 1, path.name)  # 32-bit
            self.assertEqual(header[5], 1, path.name)  # little endian
            e_type, e_machine = struct.unpack_from("<HH", header, 16)
            self.assertEqual(e_type, 3, path.name)  # shared object
            self.assertEqual(e_machine, 40, path.name)  # ARM
            e_flags = struct.unpack_from("<I", header, 36)[0]
            self.assertEqual(e_flags & 0xFF000000, 0x05000000, path.name)  # EABI5
            self.assertEqual(e_flags & 0x400, 0, path.name)  # soft float

    def test_payload_has_no_debug_or_private_strings(self):
        for path in (PLUGIN, SHIM):
            data = path.read_bytes()
            for marker in (b".debug_", b"/home/", b"/var/home", b"zig-cache", b"/Users/"):
                self.assertNotIn(marker, data, f"{path.name}: {marker!r}")

    def test_plugin_does_not_log_the_auth_password(self):
        self.assertNotIn(b"auth_passwd", PLUGIN.read_bytes())

    @unittest.skipUnless(os.environ.get("MMPBXRVSIPDEV_163"), "set MMPBXRVSIPDEV_163 to the 16.3 plugin")
    def test_patch_is_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "patched.so"
            subprocess.run(
                [sys.executable, "-I", str(PATCHER), os.environ["MMPBXRVSIPDEV_163"], str(out)],
                check=True,
                capture_output=True,
            )
            self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(),
                             hashlib.sha256(PLUGIN.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()

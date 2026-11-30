"""Verify that GUI installation provisions the matching EasyMesh runtime."""
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest

GUI = Path(__file__).resolve().parents[1] / "decompressed/gui_file"
PACKAGES = GUI / "usr/share/modgui/easymesh"
RUNTIME = "usr/sbin/easymesh-agent"
SERVICE = "etc/init.d/easymesh-agent"
HELPER = "usr/libexec/easymesh-apply"
CONFIG = "etc/config/easymesh_agent"
TARGETS = (
    ("mips-be-uclibc", "mips", 2, b"\0\x08", "/lib/ld-uClibc.so.0"),
    ("armv7-glibc", "armv7l", 1, b"\x28\0", "/lib/ld-linux.so.3"),
)


class EasyMeshPayload(unittest.TestCase):
    def test_archives_have_regular_root_owned_files_and_matching_abi(self):
        expected = {RUNTIME: 0o755, SERVICE: 0o755, HELPER: 0o755, CONFIG: 0o600}
        for abi, _, endian, machine, loader in TARGETS:
            with self.subTest(abi=abi), tarfile.open(PACKAGES / f"easymesh-{abi}.tar.gz") as archive:
                self.assertCountEqual(archive.getnames(), expected)
                for item in archive:
                    self.assertTrue(item.isfile())
                    self.assertEqual((item.uid, item.gid, item.mode), (0, 0, expected[item.name]))
                agent = archive.extractfile(RUNTIME).read()
                self.assertEqual(agent[:6], b"\x7fELF\x01" + bytes([endian]))
                self.assertEqual(agent[18:20], machine)
                self.assertIn(loader.encode() + b"\0", agent)
                settings = archive.extractfile(CONFIG).read()
                self.assertIn(b"option enabled '0'", settings)
                self.assertIn(b"option apply '0'", settings)


@unittest.skipUnless(shutil.which("lua"), "Lua interpreter required")
class EasyMeshProvision(unittest.TestCase):
    def put(self, relative, data, mode=0o644):
        target = self.root / relative.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(mode)
        return target

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "tmp").mkdir()
        (self.root / "etc").mkdir()
        self.put("usr/lib/libcrypto.so.1.0.0", b"firmware library")

    def firmware(self, target, *, hard_float=False, probe_ok=True):
        abi, cpu, endian, machine, loader = target
        header = bytearray(52)
        header[:6] = b"\x7fELF\x01" + bytes([endian])
        header[18:20] = machine
        header[37] = 4 if hard_float else 0
        self.put("bin/busybox", header, 0o755)
        self.put(loader, b"", 0o755)
        # Stand-ins let the fixture test filesystem effects without QEMU.
        directory = self.root / "usr/share/modgui/easymesh"
        directory.mkdir(parents=True)
        with tarfile.open(directory / f"easymesh-{abi}.tar.gz", "w:gz") as archive:
            for path, data, mode in (
                (RUNTIME, b"#!/bin/sh\necho 'Usage: test agent'\nexit 2\n" if probe_ok else b"#!/bin/sh\nexit 127\n", 0o755),
                (SERVICE, b"#!/bin/sh\necho called > service-was-run\n", 0o755),
                (HELPER, b"#!/bin/sh\n", 0o755),
                (CONFIG, b"option enabled '0'\noption apply '0'\n", 0o600),
            ):
                archive.add(self.put("fixture/" + path, data, mode), arcname=path)
        script = (PACKAGES / "provision.sh").read_text()
        script = re.sub(r"(?<![\w/])/(?:usr|etc|lib|bin|tmp)(?=/|\b)",
                        lambda match: str(self.root) + match.group(), script)
        script = script.replace('"/$path"', f'"{self.root}/$path"')
        script = script.replace('"/${path%/*}"', f'"{self.root}/${{path%/*}}"')
        # Leave the host shebang in the file and use a simulated kernel architecture.
        self.script = f"uname() {{ printf '%s\\n' {cpu}; }}\n" + script

    def provision(self):
        return subprocess.run(["sh", "-c", self.script], cwd=self.root,
                              capture_output=True, text=True)

    def test_installs_disabled_and_preserves_existing_runtime_and_configuration(self):
        self.firmware(TARGETS[1])
        self.assertEqual(self.provision().returncode, 0)
        self.assertTrue((self.root / SERVICE).exists())
        self.assertIn("enabled '0'", (self.root / CONFIG).read_text())
        self.assertFalse((self.root / "service-was-run").exists())
        self.assertFalse((self.root / "etc/rc.d/S99easymesh-agent").exists())
        self.put(CONFIG, b"existing settings", 0o600)
        agent = self.put(RUNTIME, b"existing runtime", 0o755)
        self.assertEqual(self.provision().returncode, 0)
        self.assertEqual(agent.read_bytes(), b"existing runtime")
        self.assertEqual((self.root / CONFIG).read_bytes(), b"existing settings")

    def test_native_multiap_takes_priority(self):
        self.firmware(TARGETS[0])
        self.put("usr/bin/multiap_agent", b"native", 0o755)
        self.assertEqual(self.provision().returncode, 0)
        self.assertFalse((self.root / RUNTIME).exists())

    def test_unsupported_abi_provisions_nothing(self):
        self.firmware(TARGETS[1], hard_float=True)
        self.assertEqual(self.provision().returncode, 0)
        self.assertFalse((self.root / RUNTIME).exists())

    def test_failed_loader_probe_writes_no_runtime(self):
        self.firmware(TARGETS[0], probe_ok=False)
        result = self.provision()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot load", result.stdout)
        self.assertFalse((self.root / RUNTIME).exists())
        self.assertEqual(list((self.root / "tmp").iterdir()), [])

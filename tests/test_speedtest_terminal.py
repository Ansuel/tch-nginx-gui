"""Exercise Ookla streaming through the command wrapper without a router."""

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import time
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "decompressed/gui_file/usr/share/transformer/scripts"


class SpeedtestTerminal(unittest.TestCase):
    @unittest.skipUnless(shutil.which("lua"), "Lua required")
    def test_extensions_modal_shows_only_completed_metrics(self):
        modal = SCRIPTS.parents[3] / "www/docroot/modals/applications-modal.lp"
        harness = r'''
T = function(text) return text end
gettext = {textdomain = function() end}
ngx = {var = {host = "gateway.test"}, req = {get_method = function() return "GET" end},
    print = function(value) io.write(type(value) == "table" and table.concat(value) or value) end}
package.preload.datamodel = function() return {get = function(path)
    return {{value = path:find("CPUtype") and "armv7" or "19.4"}}
end} end
package.preload["web.content_helper"] = function() return {getExactContent = function(params)
    for key in pairs(params) do params[key] = arg[3] end
end} end
package.preload["web.ui_helper"] = function()
    return setmetatable({createSimpleButton = function(_, _, options)
        return '<button id="' .. options.button.id .. '"></button>'
    end}, {__index = function() return function() return "" end end})
end
local open = io.open
io.open = function(path)
    if path == "/tmp/speedtest-result.txt" then return open(arg[2]) end
end
io.popen = function() return {read = function() return "0" end, close = function() end} end
dofile(arg[1])
'''
        progress = (
            b"Server: " + b"x" * 8192 + b"<unsafe>\n"
            b"Idle Latency:     3.75 ms (jitter: 2.90ms)\r\n"
            b"\rDownload: 15.40 Mbps [=>] 15%\rDownload: 713.00 Mbps (data used: 1.3 GB)\n"
            b"\rUpload: 12.00 Mbps [=>] 12%"
        )
        completed = (
            progress + b"\rUpload: 375.43 Mbps (data used: 591.8 MB)\n"
            b"Packet Loss: 0.0%\n"
        )
        ookla_url = "https://www.speedtest.net/result/c/12345678-1234-5678-abcd-1234567890ab"
        linked = completed + f"Result URL: {ookla_url}\n".encode()
        cases = (
            (None, "1", False, False),
            (progress, "1", False, False),
            (linked, "0", False, False),
            (linked, "1", True, True),
            (completed, "1", True, False),
            (completed + b"Result URL: https://www.speedtest.net.evil.test/result/123\n", "1", True, False),
            (completed + b'Result URL: https://www.speedtest.net/result/123"onclick="alert(1)\n', "1", True, False),
        )
        for log, installed, show_result, show_link in cases:
            with self.subTest(installed=installed, show_result=show_result, show_link=show_link), tempfile.TemporaryDirectory() as directory:
                result_file = Path(directory) / "speedtest-result.txt"
                if log is not None:
                    result_file.write_bytes(log)
                result = subprocess.run(
                    ["lua", "-", str(modal), str(result_file), installed], input=harness,
                    capture_output=True, text=True, check=True, timeout=10,
                )
                self.assertEqual('class="application-speedtest-result"' in result.stdout, show_result)
                self.assertEqual('id="btn-start_speedtest"' in result.stdout, installed == "1")
                self.assertNotIn('id="btn-stop_speedtest"', result.stdout)
                self.assertEqual('id="btn-stop_rsyncd"' in result.stdout, installed == "1")
                self.assertEqual("Share result</a>" in result.stdout, show_link)
                if show_link:
                    self.assertIn(f'href="{ookla_url}" target="_blank" rel="noopener noreferrer">Share result</a>', result.stdout)
                for text in ("15.40 Mbps", "12.00 Mbps", "data used:", "Result URL:", "unsafe", "<pre"):
                    self.assertNotIn(text, result.stdout)
                if show_result:
                    self.assertIn(
                        "Download: 713.00 Mbps<br/>Upload: 375.43 Mbps<br/>"
                        "Idle Latency: 3.75 ms<br/>Packet Loss: 0.0%", result.stdout,
                    )

    @unittest.skipUnless(shutil.which("lua"), "Lua required")
    def test_terminal_progress_rendering(self):
        result = subprocess.run(
            ["lua", "-"], cwd=SCRIPTS.parents[5],
            input=r'''
local cases = {
    {"plain\nlog\n", "plain\nlog\n"},
    {"header\n\rDownload: 5%\rDownload: 50%\rDownload: 100%\n\rUpload: 2%", "header\nDownload: 100%\nUpload: 2%"},
    {"<unsafe>\n", "<unsafe>\n"},
    {"windows\r\nlog\r\n", "windows\nlog\n"},
}
local expected, input
package.preload["datamodel"] = function()
    return {get = function() return {{value = "Requested"}} end}
end
package.preload["dkjson"] = function()
    return {encode = function(data)
        assert(data.log == expected, string.format("Unexpected log: %q", data.log))
        assert(data.state == "Requested")
        return true
    end}
end
string.untaint = function(value) return value end
ngx = {say = function() end, exit = function() end, HTTP_OK = 200}
io.open = function(path)
    assert(path == "/tmp/command_log")
    return {read = function() return input end, close = function() end}
end
for _, case in ipairs(cases) do
    input, expected = case[1], case[2]
    assert(loadfile("decompressed/gui_file/www/docroot/ajax/commandlogread.lua"))()
end
''',
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_live_output_completion_and_failure(self):
        source = (SCRIPTS / "appInstallRemoveUtility.sh").read_text()
        start = source.index("app_speedtest() {")
        function = source[start:source.index("\napp_adguardhome()", start)]
        for status in (0, 7):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "ookla").mkdir()
                binary = root / "ookla/speedtest"
                binary.write_text('''#!/bin/sh
echo "$*" > "$TEST_ROOT/args"
echo 'Download: testing'
while [ ! -f "$TEST_ROOT/release" ]; do sleep 0.05; done
echo 'Upload: testing' >&2
echo 'Result URL: https://example.test/result'
exit "$TEST_STATUS"
''')
                binary.chmod(0o755)
                command = root / "command.sh"
                command.write_text("#!/bin/sh\n" + function.replace("/opt/ookla", str(root / "ookla")).replace("/tmp/speedtest", str(root / "speedtest")) + "\napp_speedtest start\n")
                command.chmod(0o755)
                wrapper = root / "wrapper.sh"
                log = root / "command_log"
                wrapper.write_text((SCRIPTS / "wrapper.sh").read_text().replace("LOG_LOCATION=/tmp/command_log", f"LOG_LOCATION={log}"))
                lua = root / "lua"
                lua.write_text('#!/bin/sh\nprintf "%s\\n" "$2" >> "$TEST_ROOT/states"\n')
                lua.chmod(0o755)
                process = subprocess.Popen(
                    ["sh", str(wrapper), str(command)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "TEST_ROOT": str(root), "TEST_STATUS": str(status)},
                )
                try:
                    deadline = time.monotonic() + 5
                    while not (log.exists() and "Download: testing" in log.read_text()):
                        if time.monotonic() > deadline or process.poll() is not None:
                            self.fail("Speedtest output did not reach the terminal while running")
                        time.sleep(0.02)
                    self.assertIsNone(process.poll())
                    self.assertNotIn("Complete", (root / "states").read_text())
                    self.assertTrue((root / "speedtest.pid").exists())
                    self.assertIn("--progress=yes", (root / "args").read_text())
                finally:
                    (root / "release").touch()
                    process.communicate(timeout=5)
                self.assertEqual(process.returncode, status)
                saved = (root / "speedtest-result.txt").read_text()
                self.assertEqual(saved, "Download: testing\nUpload: testing\nResult URL: https://example.test/result\n")
                self.assertTrue(log.read_text().startswith(saved))
                self.assertIn("Error" if status else "Complete", (root / "states").read_text())
                if status:
                    self.assertIn("exit status 7", log.read_text())
                self.assertFalse((root / "speedtest.pid").exists())
                self.assertEqual(list(root.glob("speedtest-run.*")), [])


if __name__ == "__main__":
    unittest.main()

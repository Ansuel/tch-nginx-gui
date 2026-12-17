import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = ROOT / "decompressed/gui_file/usr/share/transformer/mappings/rpc/mmpbx.internalcalls.map"

# In-memory uci: reads and writes see the working copy, commit copies it to "live", revert
# copies live back. A write whose "section.option" matches FAIL does nothing and returns nothing,
# like a failed set_on_uci. The harness queues commitapply actions during the set and keeps
# them only when the set succeeds and commit runs, like the transformer.
HARNESS = r"""
local function copy(t) if type(t) ~= "table" then return t end local c = {} for k, v in pairs(t) do c[k] = copy(v) end return c end
local live = {
  mmpbxbrcmfxsdev = { { name = "fxs_dev_0", type = "device", o = {} }, { name = "fxs_dev_1", type = "device", o = {} } },
  mmpbxinternalnet = {
    { name = "internal_profile_0", type = "profile", o = { number = "100", enabled = "1" } },
    { name = "internal_profile_1", type = "profile", o = { number = "101", enabled = "1" } } },
  mmpbx = {
    { name = "internal_profile_0", type = "profile", o = { config = "mmpbxinternalnet" } },
    { name = "internal_profile_1", type = "profile", o = { config = "mmpbxinternalnet" } },
    { name = "internal_map_internal_profile_0", type = "internal_map", o = { profile = "internal_profile_0", device = "fxs_dev_0" } },
    { name = "internal_map_internal_profile_1", type = "internal_map", o = { profile = "internal_profile_1", device = "fxs_dev_1" } },
    { name = "incoming_map_internal_profile_0", type = "incoming_map", o = { profile = "internal_profile_0", device = { "fxs_dev_0", "fxs_dev_1" } } },
    { name = "incoming_map_internal_profile_1", type = "incoming_map", o = { profile = "internal_profile_1", device = { "fxs_dev_0" } } },
    { name = "service_clip", type = "service", o = { profile = { "sip_profile_0", "internal_profile_0", "internal_profile_1" } } },
    { name = "service_hold_internal_profile", type = "service", o = { profile = { "internal_profile_0", "internal_profile_1", "builtin_internal_profile" } } },
    { name = "service_only_zero", type = "service", o = { profile = { "internal_profile_0", "sip_profile_1" } } },
    { name = "service_hold", type = "service", o = { profile = { "sip_profile_0" } } },
    { name = "service_dnd", type = "service", o = { profile = { "internal_profile_1" } } },
  },
}
-- SETUP
local work = copy(live)
local queue, committed_queue, FAIL = {}, {}, nil
local function find(config, name)
  for i, s in ipairs(work[config] or {}) do if s.name == name then return s, i end end
end
local ucihelper = {
  get_from_uci = function(b)
    local s = find(b.config, b.sectionname)
    if not s then return "" end
    if not b.option then return s.type end
    local v = s.o[b.option]
    if v == nil then return "" end
    return copy(v)
  end,
  set_on_uci = function(b, value, ca)
    if FAIL and (b.sectionname .. "." .. tostring(b.option)):find(FAIL, 1, true) then return end
    work[b.config] = work[b.config] or {}
    local s = find(b.config, b.sectionname)
    if not b.option then
      if not s then table.insert(work[b.config], { name = b.sectionname, type = value, o = {} }) end
    else
      s.o[b.option] = copy(value)
    end
    if ca then ca:newset(b.config .. "." .. b.sectionname) end
  end,
  delete_on_uci = function(b, ca)
    local s, i = find(b.config, b.sectionname)
    if not s then return end
    if b.option then s.o[b.option] = nil else table.remove(work[b.config], i) end
    if ca then ca:newdelete(b.config .. "." .. b.sectionname) end
  end,
  foreach_on_uci = function(b, fn)
    if not live[b.config] then return false end
    for _, s in ipairs(copy(work[b.config])) do
      if s.type == b.sectionname then
        local t = copy(s.o) t[".name"] = s.name
        fn(t)
      end
    end
    return true
  end,
  commit = function(b) live[b.config] = copy(work[b.config]) return true end,
  revert = function(b) work[b.config] = copy(live[b.config]) return true end,
}
mapper = function() return ucihelper end
commitapply = { newset = function(_, p) queue[#queue + 1] = p end, newdelete = function(_, p) queue[#queue + 1] = p end }
local MAPPING
register = function(m) MAPPING = m end
assert(loadfile(MAPFILE))()

-- Runs one SPV like the transformer: the setter runs first; the mapping is tracked (so commit or revert
-- hooks run) only when the setter returned without error. On failure the queue is dropped and the
-- uncommitted delta stays in the shared cursor: a later commit of the config would write it.
local function run(payload)
  queue = {}
  local pcr, svalue, errmsg = pcall(MAPPING.set.save, MAPPING, "save", payload)
  if pcr and (svalue or not errmsg) then
    MAPPING.commit()
    committed_queue = queue
    return true
  end
  committed_queue = {}
  return false, tostring(pcr and errmsg or svalue)
end

local function dump(config, store)
  local out = {}
  for _, s in ipairs((store or live)[config] or {}) do
    local keys = {}
    for k in pairs(s.o) do keys[#keys + 1] = k end
    table.sort(keys)
    local parts = {}
    for _, k in ipairs(keys) do
      local v = s.o[k]
      parts[#parts + 1] = k .. "=" .. (type(v) == "table" and table.concat(v, ",") or v)
    end
    out[#out + 1] = s.name .. ":" .. s.type .. "{" .. table.concat(parts, " ") .. "}"
  end
  table.sort(out)
  return table.concat(out, "\n")
end
-- no uncommitted delta may stay in the shared cursor after a failed request
local function assert_clean()
  for _, c in ipairs({ "mmpbx", "mmpbxinternalnet" }) do
    assert(dump(c, work) == dump(c, live), "leftover delta in " .. c .. ":\n" .. dump(c, work))
  end
end
local function state() return dump("mmpbxinternalnet") .. "\n--\n" .. dump("mmpbx") end
local function fields(...) return table.concat({ ... }, "|") end
local function rows(...) return table.concat({ ... }, ";") end
local UNCHANGED = rows(fields("internal_profile_0", "100", "1", "fxs_dev_0", "fxs_dev_0,fxs_dev_1"),
                       fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_0"))
local BEFORE = state()
"""


class InternalCallsMapTests(unittest.TestCase):
    def lua(self, body, setup=""):
        script = f"MAPFILE = {str(MAP)!r}\n" + HARNESS.replace("-- SETUP", setup) + body
        result = subprocess.run(["lua", "-"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_declares_one_writable_string_parameter(self):
        self.lua("local p = MAPPING.objectType.parameters.save\n"
                 "assert(p.access == 'readWrite' and p.type == 'string')\n"
                 "assert(MAPPING.objectType.name == 'rpc.mmpbx.internalcalls.')\n"
                 "assert(MAPPING.objectType.minEntries == 1 and MAPPING.objectType.maxEntries == 1)")

    def test_unchanged_save_writes_nothing_and_queues_nothing(self):
        self.lua("assert(run(UNCHANGED))\nassert(state() == BEFORE)\nassert(#committed_queue == 0)")

    def test_changed_save_commits_both_configs_and_queues_restart(self):
        self.lua("""
          local ok = run(rows(fields("internal_profile_0", "200", "0", "", "fxs_dev_1"),
                              fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_0")))
          assert(ok)
          local s = state()
          assert(s:find("internal_profile_0:profile{enabled=0 number=200}", 1, true), s)
          assert(not s:find("internal_map_internal_profile_0", 1, true), s)
          assert(s:find("incoming_map_internal_profile_0:incoming_map{device=fxs_dev_1 profile=internal_profile_0}", 1, true), s)
          assert(#committed_queue > 0)
          local nets = {}
          for _, p in ipairs(committed_queue) do nets[p:match("^[^.]+")] = true end
          assert(nets.mmpbx and nets.mmpbxinternalnet, "both configs queued")
        """)

    def test_failing_write_in_the_middle_reverts_both_configs_and_queues_nothing(self):
        # number of profile 0 and the new profile's config write succeed first, then the ring write fails
        self.lua("""
          FAIL = "incoming_map_internal_profile_1.device"
          local ok, err = run(rows(fields("internal_profile_0", "200", "1", "fxs_dev_0", "fxs_dev_0,fxs_dev_1"),
                                   fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_1")))
          assert(not ok and tostring(err):find("write failed", 1, true), tostring(err))
          assert(state() == BEFORE, state())
          assert_clean()
          assert(#committed_queue == 0)
        """)

    def test_failing_write_on_the_second_config_reverts_the_first(self):
        self.lua("""
          FAIL = "internal_profile_2.config"
          local ok = run(UNCHANGED .. ";" .. fields("new", "555", "1", "", ""))
          assert(not ok)
          assert(state() == BEFORE, state())
          assert_clean()
          assert(#committed_queue == 0)
        """)

    def test_new_row_is_created_complete_with_incoming_map_and_services(self):
        self.lua("""
          assert(run(UNCHANGED .. ";" .. fields("new", "*55*7", "1", "", "fxs_dev_1")))
          local s = state()
          for _, expected in ipairs({
            "internal_profile_2:profile{enabled=1 network=internal_net number=*55*7}",
            "internal_profile_2:profile{config=mmpbxinternalnet}",
            "incoming_map_internal_profile_2:incoming_map{device=fxs_dev_1 profile=internal_profile_2}",
            "service_clip:service{profile=sip_profile_0,internal_profile_0,internal_profile_1,internal_profile_2}",
            "service_hold_internal_profile:service{profile=internal_profile_0,internal_profile_1,builtin_internal_profile,internal_profile_2}",
            "service_only_zero:service{profile=internal_profile_0,sip_profile_1,internal_profile_2}",
            "service_hold:service{profile=sip_profile_0}",
            "service_dnd:service{profile=internal_profile_1}" }) do
            assert(s:find(expected, 1, true), expected .. "\\n" .. s)
          end
          assert(not s:find("internal_map_internal_profile_2", 1, true), s)
        """)

    def test_new_row_without_rings_still_gets_an_incoming_map(self):
        self.lua("""
          assert(run(UNCHANGED .. ";" .. fields("new", "555", "1", "", "")))
          assert(state():find("incoming_map_internal_profile_2:incoming_map{profile=internal_profile_2}", 1, true), state())
        """)

    def test_new_row_with_calls_from_gets_an_internal_map(self):
        self.lua("""
          assert(run(UNCHANGED .. ";" .. fields("new", "555", "0", "fxs_dev_0", "")))
          local s = state()
          assert(s:find("internal_map_internal_profile_2:internal_map{device=fxs_dev_0 profile=internal_profile_2}", 1, true), s)
          assert(s:find("enabled=0 network=internal_net number=555", 1, true), s)
        """)

    def test_service_reference_skips_profile_without_internal_map(self):
        self.lua("""
          assert(run(UNCHANGED .. ";" .. fields("new", "555", "1", "", "")))
          assert(state():find("service_only_zero:service{profile=internal_profile_0,sip_profile_1,internal_profile_2}", 1, true))
        """, setup='for i, s in ipairs(live.mmpbx) do if s.name == "internal_map_internal_profile_0" then table.remove(live.mmpbx, i) break end end')

    def test_clearing_calls_from_deletes_the_internal_map(self):
        self.lua("""
          assert(run(rows(fields("internal_profile_0", "100", "1", "fxs_dev_0", "fxs_dev_0,fxs_dev_1"),
                          fields("internal_profile_1", "101", "1", "", "fxs_dev_0"))))
          assert(not state():find("internal_map_internal_profile_1", 1, true), state())
        """)

    def test_ring_save_keeps_devices_the_form_cannot_list(self):
        setup = ('for _, s in ipairs(live.mmpbx) do if s.name == "incoming_map_internal_profile_1" then '
                 's.o.device = { "fxs_dev_0", "dect_dev_3" } end end')
        # the page sends the devices it cannot list as part of the ring; the mapping accepts a name that is
        # already in the current ring, and writes exactly the list it gets
        self.lua("""
          local keep = rows(fields("internal_profile_0", "100", "1", "fxs_dev_0", "fxs_dev_0,fxs_dev_1"),
                            fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_0,dect_dev_3"))
          assert(run(keep))
          assert(state() == BEFORE)
          assert(run(rows(fields("internal_profile_0", "100", "1", "fxs_dev_0", "fxs_dev_0,fxs_dev_1"),
                          fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_1,dect_dev_3"))))
          assert(state():find("incoming_map_internal_profile_1:incoming_map{device=fxs_dev_1,dect_dev_3 profile=internal_profile_1}", 1, true), state())
          -- a name that is neither known nor already in the ring is rejected
          assert(not run(rows(fields("internal_profile_0", "100", "1", "fxs_dev_0", "fxs_dev_0,dect_dev_3"))))
          assert_clean()
        """, setup)

    def test_ring_device_removed_by_the_payload_is_removed(self):
        setup = ('for _, s in ipairs(live.mmpbx) do if s.name == "incoming_map_internal_profile_1" then '
                 's.o.device = { "fxs_dev_0", "dect_dev_3" } end end')
        self.lua("""
          assert(run(rows(fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_0"))))
          assert(state():find("incoming_map_internal_profile_1:incoming_map{device=fxs_dev_0 profile=internal_profile_1}", 1, true), state())
        """, setup)

    def test_failed_setter_returns_nil_and_message_and_reverts_by_itself(self):
        # the transformer tracks a mapping (and so calls revert) only after the setter succeeded
        self.lua("""
          FAIL = "incoming_map_internal_profile_1.device"
          local pcr, value, err = pcall(MAPPING.set.save, MAPPING, "save",
            rows(fields("internal_profile_0", "200", "1", "fxs_dev_0", "fxs_dev_0,fxs_dev_1"),
                 fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_1")))
          assert(pcr and value == nil and tostring(err):find("write failed", 1, true), tostring(value) .. tostring(err))
          assert_clean()
        """)

    def test_all_rings_cleared_removes_the_device_list(self):
        self.lua("""
          assert(run(rows(fields("internal_profile_0", "100", "1", "fxs_dev_0", ""),
                          fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_0"))))
          assert(state():find("incoming_map_internal_profile_0:incoming_map{profile=internal_profile_0}", 1, true), state())
        """)

    def test_anonymous_maps_are_updated_in_place(self):
        self.lua("""
          assert(run(UNCHANGED) and #committed_queue == 0)
          assert(run("internal_profile_1|101|1|fxs_dev_0|fxs_dev_1"))
          assert(find("mmpbx", "cfg123").o.device == "fxs_dev_0")
          assert(find("mmpbx", "cfg456").o.device[1] == "fxs_dev_1")
          assert(not find("mmpbx", "internal_map_internal_profile_1"))
          assert(not find("mmpbx", "incoming_map_internal_profile_1"))
          assert(run("internal_profile_1|101|1||fxs_dev_1"))
          assert(not find("mmpbx", "cfg123"))
        """, 'live.mmpbx[4].name = "cfg123"; live.mmpbx[6].name = "cfg456"')

    def test_missing_maps_are_created(self):
        setup = ('for i = #live.mmpbx, 1, -1 do local n = live.mmpbx[i].name '
                 'if n:find("internal_profile_1", 1, true) and n:find("_map_", 1, true) then table.remove(live.mmpbx, i) end end\n')
        self.lua("""
          assert(run(rows(fields("internal_profile_0", "100", "1", "fxs_dev_0", "fxs_dev_0,fxs_dev_1"),
                          fields("internal_profile_1", "101", "1", "fxs_dev_0", "fxs_dev_1"))))
          local s = state()
          assert(s:find("internal_map_internal_profile_1:internal_map{device=fxs_dev_0 profile=internal_profile_1}", 1, true), s)
          assert(s:find("incoming_map_internal_profile_1:incoming_map{device=fxs_dev_1 profile=internal_profile_1}", 1, true), s)
        """, setup)

    def test_row_order_does_not_change_the_result(self):
        # the same save with the rows in two orders must give the same uci result
        out = self.lua("""
          local a = fields("internal_profile_0", "200", "0", "", "fxs_dev_1")
          local b = fields("internal_profile_1", "101", "1", "fxs_dev_0", "fxs_dev_1")
          local c = fields("new", "555", "1", "fxs_dev_1", "fxs_dev_0")
          local results = {}
          for _, payload in ipairs({ rows(a, b, c), rows(c, b, a), rows(b, c, a) }) do
            live = copy(BEFORE_LIVE) work = copy(BEFORE_LIVE)
            assert(run(payload))
            results[#results + 1] = state()
          end
          assert(results[1] == results[2] and results[2] == results[3], results[1] .. "\\n==\\n" .. results[2])
          assert(results[1]:find("internal_profile_2", 1, true))
        """, setup="BEFORE_LIVE = copy(live)")

    def test_invalid_input_is_rejected_without_a_write(self):
        bad = {
            "malformed": "'internal_profile_0|100|1'",
            "number charset": "rows(fields('internal_profile_0', '10a', '1', '', ''))",
            "number empty": "rows(fields('internal_profile_0', '', '1', '', ''))",
            "number long": "rows(fields('internal_profile_0', string.rep('1', 33), '1', '', ''))",
            "duplicate number": "rows(fields('internal_profile_0', '5', '1', '', ''), fields('internal_profile_1', '5', '1', '', ''))",
            "number of an untouched profile": "rows(fields('internal_profile_0', '101', '1', '', ''))",
            "unknown profile": "rows(fields('internal_profile_9', '100', '1', '', ''))",
            "repeated profile": "rows(fields('internal_profile_0', '100', '1', '', ''), fields('internal_profile_0', '100', '1', '', ''))",
            "two new rows": "rows(fields('new', '7', '1', '', ''), fields('new', '8', '1', '', ''))",
            "bad enabled": "rows(fields('internal_profile_0', '100', 'yes', '', ''))",
            "unknown from": "rows(fields('internal_profile_0', '100', '1', 'nope_dev_0', ''))",
            "unknown ring device": "rows(fields('internal_profile_0', '100', '1', '', 'nope_dev_0'))",
            "repeated ring device": "rows(fields('internal_profile_0', '100', '1', '', 'fxs_dev_0,fxs_dev_0'))",
            "empty payload": "''",
        }
        for label, expr in bad.items():
            with self.subTest(label):
                self.lua(f"local ok = run({expr})\nassert(not ok)\nassert(state() == BEFORE)\nassert(#committed_queue == 0)")

    def test_profile_unknown_to_mmpbx_is_rejected(self):
        setup = 'table.remove(live.mmpbx, 2)'
        self.lua("assert(not run(rows(fields('internal_profile_1', '101', '1', '', ''))))", setup)

    def test_commit_resets_the_transaction(self):
        # a second request after a failure must not revert or commit the first one's configs
        self.lua("""
          FAIL = "incoming_map_internal_profile_1.device"
          assert(not run(rows(fields("internal_profile_1", "101", "1", "fxs_dev_1", "fxs_dev_1"))))
          FAIL = nil
          assert(run(UNCHANGED))
          assert(state() == BEFORE)
        """)

    @unittest.skipUnless(shutil.which("luac"), "luac is not installed")
    def test_map_parses(self):
        subprocess.run(["luac", "-p", MAP], check=True)


if __name__ == "__main__":
    unittest.main()

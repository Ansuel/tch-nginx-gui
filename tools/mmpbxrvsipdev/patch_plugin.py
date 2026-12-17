"""Patch the 16.3 uClibc plugin to load under glibc without section headers.
- dynstr 'libc.so.0' -> 'libc.so.6' (same length)
- DT_NEEDED 'ld-uClibc.so.0' -> repointed at the 'libc.so.6' string (duplicate NEEDED, harmless).
- 3 imports renamed mm* -> sh* (same length), served by the layout shims in libcapn.so.1.
- the REGISTER log line no longer prints the auth password (', auth_passwd=%s' zeroed)."""
import sys, struct
from elftools.elf.elffile import ELFFile
src, dst = sys.argv[1], sys.argv[2]
data = bytearray(open(src, 'rb').read())
e = ELFFile(open(src, 'rb'))
dyn = next(s for s in e.iter_segments() if s['p_type'] == 'PT_DYNAMIC')
tags = list(dyn.iter_tags())
strtab_va = next(t['d_val'] for t in tags if t['d_tag'] == 'DT_STRTAB')
def va2off(va):
    for s in e.iter_segments():
        if s['p_type'] == 'PT_LOAD' and s['p_vaddr'] <= va < s['p_vaddr'] + s['p_filesz']:
            return va - s['p_vaddr'] + s['p_offset']
    raise ValueError(hex(va))
strtab = va2off(strtab_va)
def name_at(i):
    o = strtab + i; return bytes(data[o:data.index(0, o)]).decode()
libc_idx = None
for t in tags:
    if t['d_tag'] == 'DT_NEEDED' and name_at(t['d_val']) == 'libc.so.0':
        libc_idx = t['d_val']; o = strtab + libc_idx + len('libc.so.'); assert data[o:o+1] == b'0'; data[o:o+1] = b'6'
assert libc_idx is not None
dyn_off = dyn['p_offset']; done = 0
for k in range(dyn['p_filesz'] // 8):
    tag, val = struct.unpack_from('<iI', data, dyn_off + 8 * k)
    if tag == 1 and name_at(val) in ('ld-uClibc.so.0', 'ld-uClibc.so.6'):  # shares its tail with 'libc.so.0'
        struct.pack_into('<iI', data, dyn_off + 8 * k, 1, libc_idx); done += 1
assert done == 1, done
# String offsets referenced by dynsym and DT_NEEDED: a rename must not hit a shared suffix.
hash_off = va2off(next(t['d_val'] for t in tags if t['d_tag'] == 'DT_HASH'))
symtab = va2off(next(t['d_val'] for t in tags if t['d_tag'] == 'DT_SYMTAB'))
nsyms = struct.unpack_from('<I', data, hash_off + 4)[0]
refs = [struct.unpack_from('<I', data, symtab + 16 * i)[0] for i in range(nsyms)]
refs += [t['d_val'] for t in tags if t['d_tag'] == 'DT_NEEDED']
for old, new in (('mmDevInitialiseDeviceConfig', 'shDevInitialiseDeviceConfig'),
                 ('mmDevConstruct', 'shDevConstruct'), ('mmConnRtcpConstruct', 'shConnRtcpConstruct')):
    idx = [r for r in refs if name_at(r) == old]
    assert len(idx) == 1, (old, idx)
    i = idx[0]
    assert not [r for r in refs if i < r < i + len(old)], old  # no suffix sharing
    data[strtab + i:strtab + i + len(old)] = new.encode()
    print(f'{old} -> {new} at file 0x{strtab + i:x}')
# addAuthAccount logs the SIP password at trace level > 3: cut the format at ', auth_passwd=%s'.
tail = b', auth_passwd=%s\0'
assert data.count(b'auth_passwd') == 1 and data.count(tail) == 1
o = data.index(tail)
assert data[o - 12:o] == b'auth_user=%s'
data[o:o + len(tail) - 1] = bytes(len(tail) - 1)  # zero the whole field: also drops the 'auth_passwd' string
print(f'auth_passwd log field cut at file 0x{o:x}')
open(dst, 'wb').write(data)
print('ok')

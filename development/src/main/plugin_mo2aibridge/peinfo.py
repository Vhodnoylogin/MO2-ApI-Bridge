"""Bounded static PE metadata. Never load the inspected image."""
import struct

MAX_BYTES = 32 * 1024 * 1024


def headers(data, *, dll=True):
    def read(fmt, offset):
        try:
            return struct.unpack_from('<' + fmt, data, offset)
        except struct.error as exc:
            raise ValueError('Truncated PE') from exc

    pe, = read('I', 60)
    if data[:2] != b'MZ' or data[pe:pe+4] != b'PE\0\0':
        raise ValueError('Invalid PE signature')
    machine, count, size, flags = read('HH12xHH', pe + 4)
    optional = pe + 24
    magic, = read('H', optional)
    directory = {0x10b: 96, 0x20b: 112}.get(magic)
    if not directory or size < directory or not 1 <= count <= 96 or bool(flags & 0x2000) != dll:
        raise ValueError('Invalid DLL header' if dll else 'Invalid executable header')
    if optional + size + count * 40 > len(data):
        raise ValueError('Truncated section table')
    sections = [read('III', optional + size + i * 40 + 12) for i in range(count)]

    def offset(rva, length):
        hits = [start + rva - base for base, length_on_disk, start in sections
                if base <= rva and rva - base + length <= length_on_disk]
        if len(hits) != 1 or hits[0] + length > len(data):
            raise ValueError('Invalid section reference')
        return hits[0]

    imports = []
    if read('I', optional + directory - 4)[0] >= 2:
        if size < directory + 16:
            raise ValueError('Missing import directory')
        table, length = read('II', optional + directory + 8)
        if table:
            for i in range(min(1024, length // 20)):
                entry = read('5I', offset(table + 20*i, 20))
                if not any(entry):
                    break
                start = offset(entry[3], 1)
                end = data.find(b'\0', start, start + 256)
                if end <= start:
                    raise ValueError('Invalid import name')
                offset(entry[3], end - start + 1)
                imports.append(data[start:end].decode('ascii'))
            else:
                raise ValueError('Unterminated or excessive imports')
    return dict(machine=machine, architecture={0x8664: 'x64', 0x14c: 'x86',
                0xaa64: 'ARM64'}.get(machine, 'unknown'), imports=imports)

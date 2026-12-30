"""Bounded decompression for TES5 records and archive members."""
import zlib


def inflate(raw, expected, subject):
    """The caller bounds the declared size. Reject excess output and trailing streams."""
    reader = zlib.decompressobj()
    try:
        data = reader.decompress(raw, expected + 1)
    except zlib.error as exc:
        raise ValueError(f'invalid {subject} zlib data') from exc
    if len(data) != expected or not reader.eof or reader.unused_data:
        raise ValueError(f'{subject} length mismatch')
    return data


def _length(data, pos):
    """Only a saturated four-bit length has extension bytes."""
    size = 15
    while pos < len(data):
        extra = data[pos]
        pos += 1
        size += extra
        if extra < 255:
            return size, pos
    raise ValueError('short LZ4 length')


def _expand(data, history, end, floor):
    """Append one LZ4 block. Independent blocks cannot refer back past floor."""
    pos, stop, written = 0, len(data), len(history)
    while pos < stop:
        token = data[pos]
        pos += 1
        size = token >> 4
        if size:
            if size == 15:
                size, pos = _length(data, pos)
            written += size
            if pos + size > stop or written > end:
                raise ValueError('invalid LZ4 literals')
            history += data[pos:pos + size]
            pos += size
        if pos == stop:
            return
        if pos + 2 > stop:
            raise ValueError('short LZ4 offset')
        back = data[pos] | data[pos + 1] << 8
        pos += 2
        size = token & 15
        if size == 15:
            size, pos = _length(data, pos)
        size += 4
        start = written - back
        written += size
        if not back or start < floor or written > end:
            raise ValueError('invalid LZ4 match')
        if size <= back:
            history += history[start:start + size]
        else:
            # Overlap repeats the existing suffix. Bound the run before allocating.
            pattern = history[start:]
            repeats, tail = divmod(size, back)
            history += pattern * repeats
            history += pattern[:tail]


def _frame(raw, expected):
    at = 4

    def take(n):
        nonlocal at
        at += n
        if at > len(raw):
            raise ValueError('short LZ4 frame')
        return raw[at-n:at]

    flags, bd = take(2)
    if flags & 0xc3 != 0x40 or bd & 0x8f or not 4 <= bd >> 4 <= 7:
        raise ValueError('unsupported LZ4 frame')
    maximum = 1 << (8 + 2 * (bd >> 4))
    if flags & 8 and int.from_bytes(take(8), 'little') != expected:
        raise ValueError('wrong LZ4 content size')
    take(1)  # Frame checksum is not used as proof of file identity.
    output = bytearray()
    while True:
        field = int.from_bytes(take(4), 'little')
        if not field:
            break
        size = field & 0x7fffffff
        if not 0 < size <= maximum:
            raise ValueError('oversized LZ4 block')
        data = take(size)
        if field >> 31:
            if len(output) + size > expected:
                raise ValueError('LZ4 block exceeds declared output')
            output.extend(data)
        else:
            start = len(output)
            _expand(data, output, min(expected, start + maximum), start if flags & 32 else 0)
        if flags & 16:
            take(4)
    if flags & 4:
        take(4)
    if at != len(raw):
        raise ValueError('trailing LZ4 bytes')
    return output


def decode(data, version, limit):
    if len(data) < 5:
        raise ValueError('missing BSA compressed size')
    size = int.from_bytes(data[:4], 'little')
    if size > limit:
        raise ValueError('oversized BSA decompressed member')
    raw = data[4:]
    if version == 104:
        return inflate(raw, size, 'BSA member')
    if version == 105 and raw.startswith(b'\x04\x22\x4d\x18'):
        out = _frame(raw, size)
    else:
        raise ValueError('unsupported BSA compression')
    if len(out) != size:
        raise ValueError('incorrect BSA unpacked size')
    return bytes(out)

"""Offline TES5 script interfaces. The live parser and its stricter version gate stay unchanged."""
from dataclasses import dataclass
from struct import unpack_from
from sys import intern

from .binary import Cursor


@dataclass(slots=True)
class Interface:
    name: str
    parent: str
    properties: dict
    functions: frozenset
    strings: frozenset
    version: str
    calls: frozenset


def _header(data):
    reader = Cursor(data, 'truncated PEX interface', endian='big')
    take, u, skip = reader.take, reader.number, reader.skip
    if take(5) != bytes.fromhex('fa57c0de03'):
        raise ValueError('unsupported PEX header')
    minor = u(1)
    if minor not in (1, 2) or u() != 1:
        raise ValueError('unsupported PEX dialect')
    skip(8)
    for _ in range(3):
        skip(u())
    table = [take(u()) for _ in range(u())]
    debug = u(1)
    if debug == 1:
        skip(8)
        for _ in range(u()):
            skip(7)
            skip(2 * u())
    elif debug:
        raise ValueError('invalid PEX debug header')
    skip(3 * u())
    if u() != 1:
        raise ValueError('expected one PEX object')
    return reader, minor, table


def pex_layout(blob, script):
    """Check declarations with the live parser. A nonstandard size is offline evidence only."""
    from mo2_readers.pex_format import declarations

    raw = blob[:]
    try:
        declarations(raw, script)
        return 'standard'
    except ValueError as failure:
        if str(failure) != 'wrong PEX object size':
            raise
    reader, _, _ = _header(raw)
    reader.skip(2)  # The strict reader already verified the class symbol.
    pos = reader.pos
    remaining = len(raw) - pos - 4
    if unpack_from('<I', raw, pos)[0] != remaining:
        raise ValueError('wrong PEX object size')
    # Re-run full validation over a temporary byte string. Neither the PEX on
    # disk nor the live parser is changed. Never publish these as declarations.
    declarations(raw[:pos] + (remaining + 4).to_bytes(4, 'big') + raw[pos + 4:], script)
    return 'little_endian_payload_only'


_VALUE_WIDTH = (0, 2, 2, 4, 4, 1)


def decode(data):
    from mo2_readers.pex_format import OPERANDS

    reader, minor, table = _header(data)
    u, skip = reader.number, reader.skip

    def symbol():
        return intern(table[u()].decode('ascii').casefold())

    def value(*, read=False):
        kind = u(1)
        width = _VALUE_WIDTH[kind]
        if read:
            return kind, u(width)
        skip(width)

    calls = set()

    def function():
        skip(8)
        flags = u(1)
        if flags & ~3:
            raise ValueError('invalid PEX function flags')
        skip(4 * u())
        skip(4 * u())
        for _ in range(u()):
            op = u(1)
            if op == 25:  # CALLSTATIC class, function, destination, argument count, arguments
                a, b = value(read=True), value(read=True)
                if a[0] == b[0] == 1:
                    calls.add((intern(table[a[1]].decode('ascii').casefold()),
                               intern(table[b[1]].decode('ascii').casefold())))
                value()
            else:
                for _ in range(OPERANDS[op]):
                    value()
            if op in (23, 24, 25):
                kind, n = value(read=True)
                if kind != 3 or n > 255:
                    raise ValueError('invalid PEX call')
                for _ in range(n):
                    value()

    name = symbol()
    size = reader.take(4)
    if (int.from_bytes(size, 'big') != len(data) - reader.pos + 4 and
            int.from_bytes(size, 'little') != len(data) - reader.pos):
        raise ValueError('unqualified PEX object length')
    parent = symbol()
    skip(8)
    for _ in range(u()):
        skip(8)
        value()
    props = {}
    for _ in range(u()):
        key, type_name = symbol(), symbol()
        if key in props:
            raise ValueError('duplicate PEX property')
        props[key] = type_name
        skip(6)
        flags = u(1)
        if flags not in (1, 2, 3, 5, 6, 7):
            raise ValueError('invalid PEX property')
        if flags & 4:
            symbol()
        else:
            for bit in (1, 2):
                if flags & bit:
                    function()
    names = set()
    for _ in range(u()):
        symbol()
        for _ in range(u()):
            names.add(symbol())
            function()
    if reader.pos != len(data):
        raise ValueError('trailing PEX data')
    symbols = frozenset(intern(b.decode('ascii').casefold()) for b in table
                        if 0 < len(b) < 100 and b.isascii() and b.replace(b'_', b'a').isalnum())
    return Interface(name, parent, props, frozenset(names), symbols, f'3.{minor}', frozenset(calls))


class Scripts:
    def __init__(self, assets):
        self.assets = assets
        self.loaded = {}

    def load(self, name):
        if name not in self.loaded:
            path = f'scripts/{name}.pex'
            info = self.assets.extract(path, 'interface', decode)
            if info and info.name != name:
                self.assets.limits[('interface', 'PEX class differs from filename')].add(path)
                info = None
            self.loaded[name] = info
        return self.loaded[name]

    def hierarchy(self, name):
        parents, props, functions = [], {}, set()
        while name:
            if name in parents or len(parents) >= 64:
                return props, functions, 'cycle or depth limit'
            parents.append(name)
            info = self.load(name)
            if info is None:
                return props, functions, name
            for key, value in info.properties.items():
                props.setdefault(key, value)
            functions.update(info.functions)
            name = info.parent
        return props, functions, None

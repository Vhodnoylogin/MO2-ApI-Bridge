"""Inspect Skyrim NIF block tables and explicit texture slots. No render-time claims."""
from collections import Counter, defaultdict
from struct import unpack_from

from .assets import normalized
from .binary import Cursor


def texture_sets(data):
    """TES5 classic/SSE blocks with an explicit BSShaderTextureSet count and lengths."""
    reader = Cursor(data, 'truncated NIF header or block', width=4)
    get, number = reader.take, reader.number

    def string():
        size = number()
        if size > 1 << 20:
            raise ValueError('oversized NIF string')
        return get(size)

    header = b'Gamebryo File Format, Version 20.2.0.7\n'
    if get(len(header)) != header or number() != 0x14020007 or number(1) != 1 or number() != 12:
        raise ValueError('unsupported NIF header')
    count, version = number(), number()
    if count > 200_000 or version not in (83, 100):
        raise ValueError('unsupported NIF stream')
    for _ in range(3):
        reader.skip(number(1))
    types = [string() for _ in range(number(2))]
    indices = get(count * 2)
    sizes = get(count * 4)
    num = number()
    number()
    if num > 500_000:
        raise ValueError('oversized NIF string table')
    for _ in range(num):
        string()
    reader.skip(number() * 4)
    result, issues = [], []
    for i in range(count):
        kind, = unpack_from('<H', indices, i * 2)
        size, = unpack_from('<I', sizes, i * 4)
        if kind >= len(types) or reader.pos + size > len(data):
            reason = f'invalid NIF block range at block {i}, offset {reader.pos}, size {size}'
            first = next((item for item in issues if item['slot'] is None), None)
            if first:
                reason += (f". First suspect texture block {first['block']}, "
                           f"size {first['size']}, {first['reason']}")
            raise ValueError(reason)
        if types[kind] != b'BSShaderTextureSet':
            reader.skip(size)
            continue
        reader.limit = reader.pos + size
        try:
            length = number()
            if length > 64:
                raise ValueError('unexpected texture count ' + str(length))
            # Validate the entire layout before trusting any slot in this block.
            entries = [string().rstrip(b'\0') for _ in range(length)]
            if reader.pos != reader.limit:
                raise ValueError('inconsistent texture set size')
        except ValueError as exc:
            issues.append(dict(block=i, size=size, slot=None, reason=str(exc)))
            continue
        finally:
            reader.pos, reader.limit = reader.limit, len(data)
        for slot, raw in enumerate(entries):
            if not raw.lower().endswith(b'.dds'):
                continue
            try:
                name = raw.decode('utf-8')
            except UnicodeError:
                name = raw.decode('cp1252', 'replace')
            try:
                name = name.strip()
                if name.startswith(('/', '\\')) or '\0' in name:
                    raise ValueError('invalid NIF texture name')
                key = normalized(name)
            except ValueError as exc:
                issues.append(dict(block=i, slot=slot, reason=str(exc), value=name[:512]))
                continue
            result.append((i, slot, 'textures/' + key.removeprefix('textures/')))
    return tuple(result), tuple(issues)


def inspect(assets, emit, model_refs):
    """Prefer loose winners. Include mod archives, excluding baseline game-only meshes."""
    summary = Counter()
    counts = defaultdict(Counter)
    absent, references = defaultdict(dict), Counter()
    for name in sorted(assets.meshes):
        origin = assets.mod_source(name)
        source, archive = origin
        if source is None:
            summary['baseArchiveOnly'] += 1
            continue
        counts[origin]['candidates'] += 1
        if name in model_refs:
            counts[origin]['linked'] += 1
        decoded = assets.extract(name, 'textureSets', texture_sets, limit=64 << 20)
        if decoded is None:
            summary['unparsed'] += 1
            continue
        slots, issues = decoded
        record = model_refs.get(name)
        summary['partial' if issues else 'parsed'] += 1
        for issue in issues:
            rule = 'invalid_texture_block' if issue['slot'] is None else 'invalid_texture_slot'
            summary[rule] += 1
            emit('review', rule, source, mesh=name, archive=archive, record=record, **issue)
        summary['slots'] += len(slots)
        for block, slot, texture in slots:
            if texture in assets:
                continue
            references[origin] += 1
            paths = absent[origin]
            # Keep the first linked reference, or the first inventory hit if none is linked.
            previous = paths.get(texture)
            if previous is None or (previous['record'] is None and record is not None):
                paths[texture] = dict(mesh=name, block=block, slot=slot, record=record)
    for origin, paths in absent.items():
        provider, archive = origin
        names = sorted(paths)
        emit('review', 'missing_texture', provider, archive=archive, count=len(names),
             providerMeshes=dict(counts[origin]), referencedPaths=[p for p in names if paths[p]['record']],
             inventoryOnly=[p for p in names if not paths[p]['record']],
             folders=dict(Counter(p.rsplit('/', 1)[0] for p in paths)),
             references=references[origin], paths=names,
             examples=[dict(texture=p, **paths[p]) for p in names[:12]],
             origins={p: paths[p] for p in names})
    return dict(summary)

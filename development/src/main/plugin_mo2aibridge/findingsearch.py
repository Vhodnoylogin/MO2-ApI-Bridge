"""Shared filtering for compatibility findings in the agent API and the MO2 tool."""


def _fold(value):
    return value.replace('\\', '/').casefold()


def _values(item):
    if isinstance(item, dict):
        for key, value in item.items():
            if key in ('crc32', 'expectedOriginal', 'actualOriginal', 'expectedPatched',
                       'actualPatched', 'actualWinner') and type(value) is int:
                yield f'{value:08X}'
            yield from _values(value)
    elif isinstance(item, list):
        for value in item:
            yield from _values(value)
    elif item is not None:
        yield str(item)


def models(row, profile):
    """PG groups refer to the original rows so a large mesh list is serialized only once."""
    if profile is None or 'pgManifest' not in row:
        return []
    manifest = profile['generators']['pg']['manifests'][row['pgManifest']]
    return [manifest['differences'][i] for i in row['modelIndices']]


def matching(rows, level=None, query='', *, cache=None, profile=None):
    """Return original row indexes. Only the UI retains text across keystrokes."""
    if level is not None and level not in ('error', 'risk', 'review', 'gap'):
        raise ValueError('Expected a compatibility finding level')
    needle = _fold(query.strip())
    matches = []
    for i, row in enumerate(rows):
        if level is not None and row['level'] != level:
            continue
        if needle:
            text = cache.get(i) if cache is not None else None
            if text is None:
                text = _fold('\n'.join(_values([row, models(row, profile)])))
                if cache is not None:
                    cache[i] = text
            if needle not in text:
                continue
        matches.append(i)
    return matches

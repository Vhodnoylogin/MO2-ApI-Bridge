"""Shared filtering for compatibility findings in the agent API and the MO2 tool."""


def _fold(value):
    return value.replace('\\', '/').casefold()


def _values(item):
    if isinstance(item, dict):
        for value in item.values():
            yield from _values(value)
    elif isinstance(item, list):
        for value in item:
            yield from _values(value)
    elif item is not None:
        yield str(item)


def matching(rows, level=None, query='', *, cache=None):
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
                text = _fold('\n'.join(_values(row)))
                if cache is not None:
                    cache[i] = text
            if needle not in text:
                continue
        matches.append(i)
    return matches

"""Compare the native SE selection to a pinned, test-only upstream oracle."""
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from random import Random
import subprocess
import sys

sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
from skyrim_autotest import copied_profile, mo2_profile

PRIMARY = ['Skyrim.esm', 'Update.esm', 'Dawnguard.esm', 'HearthFires.esm', 'Dragonborn.esm']
REFUSED = {'refused': True}


def encode(items):
    return {k: v.hex() for k, v in items.items()}


def sample(documents, mods, plugins):
    policy = dict(enabledMods=mods, enabledPlugins=plugins, reason='Independent SE selection test')
    row = dict(documents=encode(documents), policy=policy, primary=PRIMARY)
    try:
        expected = copied_profile.preview(documents, policy)
    except (ValueError, UnicodeError):
        return row, REFUSED
    installed = [n for _, _, n in mo2_profile._rows(documents['loadorder.txt'], mods=False) if n]
    active = [p for p in installed if p in plugins or p in PRIMARY]
    row.update(mods=expected['enabledMods'], plugins=active, installed=installed)
    extra = [p for p in active if p not in plugins]
    return row, dict(activationVerified=True, additionalPrimaryPlugins=extra, copiedProfileMods=expected)


def cases():
    rng = Random(2371)
    for index, (bom, sep, mod, marker, include, request) in enumerate(product(
            (b'', b'\xef\xbb\xbf'), ('\n', '\r\n', '\r'), ('+', '-', ''), ('*', '', None),
            (True, False), (0, 1, 2, 3))):
        def raw(items):
            return bom + (sep.join(items) + (sep if index % 2 else '')).encode()
        mods = ['# mod priority', '+Одежда', '*DLC: HearthFires', '+Group_separator', '+Straße', '-Скрыто']
        if mod:
            mods.append(mod + 'Test')
        order = ['Skyrim.esm', 'Update.esm', 'База.esm', 'A.esp']
        plugins = ['; optional row', '*База.esm', '*A.esp', 'Off.esp']
        if include:
            order.append('B.esl')
        if marker is not None:
            plugins.append(marker + 'B.esl')
        documents = {'modlist.txt': raw(mods), 'plugins.txt': raw(plugins), 'loadorder.txt': raw(order)}
        targets = [['Одежда'], ['Straße', 'Одежда'], ['Test'], ['Test', 'Одежда']][request]
        requested = [['A.esp'], ['Update.esm', 'База.esm'], ['B.esl'], ['A.esp', 'База.esm']][request]
        yield sample(documents, targets, requested)
        wrong, _ = sample(documents, targets + ['aaaaaaaa', 'AAAAAAAA'], requested)
        yield wrong, REFUSED
        malformed = dict(documents)
        leaf = rng.choice(list(documents))
        malformed[leaf] += b'\r\n' + rng.choice([b'\xFF', b'../Elsewhere', b'*bad/path', b'\0'])
        yield sample(malformed, targets, requested)
    documents = {'modlist.txt': b'+New\n+Old\n-Hidden\n', 'plugins.txt': b'*A.esp\n*B.esp\nC.esp\n',
                 'loadorder.txt': b'Skyrim.esm\nA.esp\nB.esp\nC.esp\n'}
    row, expected = sample(documents, ['Old', 'New'], ['B.esp', 'A.esp'])
    yield row, expected
    # SkyrimSE 2.5.2 lists primary masters in lowercase. The live list and
    # profile files keep the original spelling. Receipts use the adapter's
    # spelling so clients can compare them directly with sourceOrder.
    lower = [p.lower() for p in PRIMARY]
    mixed = dict(row, primary=lower, rewrites=encode({
        'plugins.txt': b'*A.esp\n*B.esp\nC.esp',
        'loadorder.txt': b'Skyrim.esm\nA.esp\nB.esp\nC.esp'}))
    yield mixed, dict(expected, additionalPrimaryPlugins=['skyrim.esm'])
    # An explicitly selected primary can also be omitted from plugins.txt.
    order = b'Skyrim.esm\nUpdate.esm\nA.esp\nB.esp\nC.esp\n'
    explicit, evidence = sample(dict(documents, **{'loadorder.txt': order}),
                                ['Old', 'New'], ['Skyrim.esm', 'A.esp', 'B.esp'])
    rewritten = encode({'plugins.txt': b'*A.esp\n*B.esp\nC.esp\n', 'loadorder.txt': order})
    yield dict(explicit, primary=lower, rewrites=rewritten), dict(evidence, additionalPrimaryPlugins=['update.esm'])
    yield dict(explicit, primary=lower, plugins=['Skyrim.esm', 'A.esp', 'B.esp']), REFUSED
    # Do not relax exact selection, registration, order or the next sample.
    yield dict(mixed, primary=['different.esm']), REFUSED
    yield dict(mixed, recheck=['skyrim.esm', 'A.esp', 'B.esp']), REFUSED
    yield dict(mixed, plugins=['Skyrim.esm', 'A.esp', 'B.esp', 'C.esp']), REFUSED
    yield dict(mixed, installed=['skyrim.esm', 'A.esp', 'B.esp']), REFUSED
    yield dict(mixed, primary=['Skyrim.esm', 'skyrim.esm']), REFUSED
    yield dict(mixed, policy=dict(row['policy'], enabledPlugins=['a.esp', 'B.esp'])), REFUSED
    for field, names in [('mods', ['Old', 'New']), ('mods', ['New']), ('mods', ['New', 'Old', 'Hidden']),
                         ('plugins', ['Skyrim.esm', 'B.esp', 'A.esp']), ('plugins', ['Skyrim.esm', 'A.esp']),
                         ('plugins', ['A.esp', 'B.esp']), ('plugins', row['plugins'] + ['C.esp']),
                         ('recheck', ['A.esp']), ('installed', ['A.esp', 'B.esp'])]:
        yield {**row, field: names}, REFUSED
    for doc, changed, approved in [('plugins.txt', b'*A.esp\n*B.esp\nC.esp', True),
                                   ('plugins.txt', b'*A.esp\nB.esp', False),
                                   ('plugins.txt', b'*A.esp\n*B.esp\n*X.esp', False),
                                   ('loadorder.txt', b'Skyrim.esm\nC.esp\nA.esp\nB.esp', True),
                                   ('loadorder.txt', b'A.esp\nUnknown.esp\nB.esp', False),
                                   ('loadorder.txt', b'B.esp\nA.esp', False)]:
        yield dict(row, rewrites=encode({doc: changed})), expected if approved else REFUSED


def saved(folder):
    """Optional read-only check. Never select, touch or edit a profile."""
    count = 0
    for profile in sorted(folder.iterdir()):
        if not profile.is_dir() or profile.is_symlink() or getattr(profile, 'is_junction', lambda: False)():
            continue
        documents = mo2_profile.order_documents(profile, require_all=True)
        pins = {k: sha256(v).hexdigest() for k, v in documents.items()}
        mods = [n for _, marker, n in mo2_profile._rows(documents['modlist.txt'], mods=True)
                if marker == '+' and not n.casefold().endswith('_separator')]
        active = {n for _, marker, n in mo2_profile._rows(documents['plugins.txt'], mods=False) if marker == '*'}
        plugins = [n for _, _, n in mo2_profile._rows(documents['loadorder.txt'], mods=False) if n in active]
        assert mods and plugins, 'No explicit selections in profile'
        for size in (1, 7, 64, 256):
            row, expected = sample(documents, mods[:size], plugins[:size])
            assert expected != REFUSED, 'Oracle did not confirm the source subset'
            yield row, expected
        assert mo2_profile.pinned_order_documents(profile, pins) == documents
        count += 1
    assert count
    print(count, 'stable SE source profiles, four subsets per profile')


def compare(iterable):
    requests, expected = zip(*iterable)
    raw = b''.join(json.dumps(row, separators=(',', ':')).encode() + b'\n' for row in requests)
    output = subprocess.run([sys.argv[1]], input=raw, stdout=subprocess.PIPE, check=True, timeout=120)
    rows = list(map(json.loads, output.stdout.splitlines()))
    assert len(rows) == len(expected)
    for index, (observed, wanted) in enumerate(zip(rows, expected)):
        assert observed == wanted, (index, 'unexpected refusal' if observed == REFUSED else 'evidence mismatch')
    print(len(rows), 'matched SE projections and activation checks, including', rows.count(REFUSED), 'refusals')


if __name__ == '__main__':
    compare(cases())
    for path in sys.argv[3:]:
        compare(saved(Path(path).resolve(strict=True)))

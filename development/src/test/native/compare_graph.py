"""Compare dependency chains, alternate providers and snapshot changes with Python."""
from copy import deepcopy
from importlib import import_module
import json
from pathlib import Path
from random import Random
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_http import pkg

inspection = import_module(pkg.__name__ + ".inspection")


def reference(item):
    if item['mode'] == 'diff':
        return inspection.differences(item['before'], item['after'])
    rows, providers = inspection.plugin_index(item['plugins']), deepcopy(item['providers'])
    sample = inspection.Inspection(SimpleNamespace(ctx=SimpleNamespace(observe=lambda q, f: ('Profile', f()))))
    sample._links = lambda q, mod=None: ('Profile', rows, providers)
    sample._direct_masters = lambda name: {name.casefold(): rows[name.casefold()]} | {
        m.casefold(): dict(origin=rows[m.casefold()]['origin'], masters=[])
        for m in rows[name.casefold()]['masters'] if m.casefold() in rows and m.casefold() != name.casefold()}
    if item['mode'] == 'issues':
        return sample.diagnostics({})
    return sample.graph(item['query'])


def cases():
    rng = Random(18037)
    for iteration in range(60):
        size = 6 + iteration % 14
        names = ['Straße.esm', 'ЁЖ.esp', '𐐨.esp', '\ue123.esm'] + [f'P{i}.esl' for i in range(4, size)]
        rows, providers = [], []
        for i, name in enumerate(names):
            parents = rng.sample(names + ['missing.esp'], rng.randrange(5))
            mod = 'Х' if i % 3 == 0 else 'Y'
            rows.append(dict(plugin=name, origin=mod, active=rng.random() < .8, loadOrder=i,
                             masters=[n.upper() if rng.random() < .5 else n for n in parents]))
            if mod == 'Х':
                origins = rng.choice([['Х'], ['Х', 'Y'], ['Y'], None])
                providers.append(dict(path=name, origins=origins, winner=origins[0] if origins else None,
                                      status='found' if origins else 'native-unavailable'))
        for query in ({}, {'plugin': names[0].upper()}, {'plugin': names[-1], 'direction': 'dependents'},
                      {'plugin': names[1], 'direction': 'masters'}, {'mod': 'Х'}, {'plugin': 'none'},
                      {'plugin': 'x', 'mod': 'y'}, {'direction': 'both'}):
            yield dict(mode='graph', query=query, plugins=rows, providers=providers)
        yield dict(mode='issues', query={}, plugins=rows, providers=providers)
        for after in (rows, rows[2:], [dict(r, active=not r['active']) for r in reversed(rows)], rows+[rows[1]]):
            a = dict(schema=1, profile='Profile', instanceId='Test', mods=[dict(mod='Y')], plugins=rows)
            yield dict(mode='diff', before=a, after=dict(a, mods=[], profile='Б', plugins=after))
    yield dict(mode='diff', before={}, after={})
    yield dict(mode='graph', plugins=[dict(plugin='a'), dict(plugin='A')], query={}, providers=[])


def check(executable):
    inputs = list(cases())
    raw = ''.join(json.dumps(item) + '\n' for item in inputs).encode()
    replies = subprocess.run([executable], input=raw, stdout=subprocess.PIPE, check=True, timeout=20)
    for item, data in zip(inputs, replies.stdout.splitlines(), strict=True):
        try:
            result = reference(item)
        except ValueError as error:
            result = dict(error=str(error))
        observed = json.loads(data)
        assert result == observed, (item, result, observed)
    print(len(inputs), 'graph and snapshot cases match Python')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())

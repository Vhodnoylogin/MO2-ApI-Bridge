"""Compare activation bytes and durable order evidence without a profile or writes."""
from importlib import import_module
from itertools import product
import json
from pathlib import Path
from random import Random
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_http import pkg
ref = import_module(pkg.__name__ + '.loadorder')


def cases():
    order = ['Base.esm', 'A.esp', 'B.esl', 'C.esp']
    host = SimpleNamespace(o=SimpleNamespace(managedGame=lambda: SimpleNamespace(primaryPlugins=lambda: order[:1])),
                           _order_text=lambda raw, system: raw.decode())
    for combo in product((False, True), repeat=3):
        states = dict(zip(order, (True,) + combo))
        for flags in product(('', '*', None), repeat=3):
            rows = [s + n.lower() for n, s in zip(order[1:], flags) if s is not None]
            for saved in (order, order[:-1], order[::-1]):
                for markers in (rows, rows + rows[:1], rows[::-1], rows + ['Missing.esp'], ['*Base.esm'] + rows):
                    files = [('loadorder.txt', '\n'.join(saved).encode(), {}), ('plugins.txt', '\n'.join(markers).encode(), {})]
                    with patch.object(ref, '_order_files', lambda _: files):
                        result = ref.LoadOrder._order_disk(host, 'virtual', order, states)
                    result.pop('files')
                    yield dict(order=order, states=states, disk=saved, plugins=markers, masters=order[:1]), result

    names = ['A.esp', 'B.esl', 'C.esp', 'Лиса.esp', 'Missing.esp']
    rng = Random(921)
    for i in range(500):
        bom = i % 2 == 0
        raw = b'\xef\xbb\xbf' if bom else b''
        for _ in range(rng.randrange(14)):
            row = rng.choice([b'# Test', b'*a.ESP', b'B.esl', b'*B.esl', b'A.esp', b'c.esp', b''])
            if bom and rng.random() < 0.25:
                row = rng.choice(['Лиса.esp'.encode(), b'\xfe\xfe'])
            raw += row + rng.choice([b'\n', b'\r\n'])
        if i % 3 == 0:
            raw = raw.rstrip(b'\r\n')
        wanted = {name.lower(): bool(rng.randrange(2)) for name in rng.sample(names, rng.randrange(6))}
        updated, changed, missing, same = ref.plugin_state_bytes(raw, wanted, bytes.decode)
        active = ref.disk_activation(ref.plugin_state_lines(raw, bytes.decode), names)
        yield dict(order=names, raw=raw.hex(), wanted=wanted), dict(
            raw=updated.hex(), changed=sorted(changed), missing=missing, states=active, unchanged=same)


def transitions():
    """Run the released planner without a real profile or native writes."""
    plugins = SimpleNamespace()
    disk = SimpleNamespace(root='root', profile='profile', digest='digest')
    disk.missing = lambda report, names, cascade: dict(report, applied=False,
        reason="pluginFileMissingEntries", file={'written':False,
        'notInFile':names if cascade else sorted(x.lower() for x in names)})
    host = SimpleNamespace(o=SimpleNamespace(profile=lambda: None, pluginList=lambda: plugins),
                           ctx=SimpleNamespace(expected=lambda _: None), _order_text=bytes.decode,
                           _commit_states=lambda *args: dict(args[-2], applied=False, approved=True))
    generator = Random(1041)
    flags = SimpleNamespace(MISSING=0, INACTIVE=1, ACTIVE=2)
    with patch.dict(sys.modules, mobase=SimpleNamespace(PluginState=flags)), patch.object(ref, 'MarkerFile', lambda *a: disk):
        for i in range(3500):
            names = ['Master.esm', 'B.esp', 'C.esl', 'Лиса.esp', 'D.esp', 'E.esp'][:generator.randint(2, 6)]
            visible = names + ['Missing.esp']
            def subset(values):
                return sorted(generator.sample(values, generator.randrange(len(values) + 1)))
            def choices(values):
                return {n:bool(generator.getrandbits(1)) for n in sorted(values)}
            states = choices(names)
            masters = {n:subset(names[:j] if i%3 else visible) for j, n in enumerate(names)}
            if i%5 == 0:
                masters = {n:[v.upper() for v in required] for n,required in masters.items()}
            plugins.state = lambda name: flags.ACTIVE if states[name] else flags.INACTIVE
            plugins.masters = masters.get
            plugins.pluginNames = lambda: names
            disk.states = None if i%43 == 0 else choices(subset(names) if i%9 == 0 else names)
            wanted = choices(subset(visible if i%11 == 0 else names) or names[:1])
            body = {'set':wanted, 'cascade':bool(i%2), 'apply':bool(i%4 < 2)}
            if i%13 == 0:
                body['expectedStates'] = choices(subset(visible))
            if i%19 == 0:
                body['expectedPluginsSha256'] = 'stale'
            expected = ref.LoadOrder._plan_states(host, body, wanted, body['apply'], body['cascade'])
            expected.setdefault('approved', False)
            rows = [dict(plugin=n, masters=masters[n], active=states[n]) for n in names]
            yield dict(rows=rows, disk=disk.states, body=body), expected


def main(executable):
    items = list(cases()) + list(transitions())
    data = b''.join(json.dumps(q).encode() + b'\n' for q, _ in items)
    proc = subprocess.run([executable], input=data, check=True, capture_output=True, timeout=25)
    for (q, expected), line in zip(items, proc.stdout.splitlines(), strict=True):
        actual = json.loads(line)
        assert expected == actual, (q, expected, actual)
    print(len(items), 'order and marker scenarios match Python')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())

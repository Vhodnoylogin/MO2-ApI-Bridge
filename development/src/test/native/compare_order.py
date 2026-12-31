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


def main(executable):
    items = list(cases())
    data = b''.join(json.dumps(q).encode() + b'\n' for q, _ in items)
    proc = subprocess.run([executable], input=data, check=True, capture_output=True, timeout=25)
    for (q, expected), line in zip(items, proc.stdout.splitlines(), strict=True):
        actual = json.loads(line)
        assert expected == actual, (q, expected, actual)
    print(len(items), 'order and marker scenarios match Python')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())

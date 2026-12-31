"""Offline Qt dialog readout and launch argument parity without starting a program."""
from importlib import import_module
import json
import os
from pathlib import Path
from random import Random
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_http import pkg
pkg.i18n.set_language('en')
Launcher = import_module(pkg.__name__ + '.launch').Launcher


def cases():
    random = Random(270401)
    for size in range(500):
        args = [''.join(random.choices('Aβ中🤖_ \\\t"\\', k=random.randrange(30))) for _ in range(size % 16)]
        yield dict(binary='Dummy', argv=args)
    for value in (False, True, 0, 1, None, '1', '  yeS ', 'FaLse', 'on', 'off', 3, -9, 'abc'):
        yield dict(binary='tool', args=['', '"x y"'], wait=value)
    for value in (0, 0.5, '0', None, False, True, '-12', 9999999999, 'nan', 'inf', [123], '', '3.5'):
        yield dict(binary='x', wait=True, timeout=value)
    for extra in (dict(args=None), dict(args=[], argv=[]), dict(argv=None), dict(args=[False]), dict(argv=['a\0']),
                  dict(cwd='b\0'), dict(cwd=[]), dict(binary=' '), dict(binary='a\0')):
        yield dict({'binary': 'a'}, **extra)


class Reference:
    arguments = staticmethod(Launcher.arguments)

    @staticmethod
    def timeout(key):
        assert key == 'runWait'
        return 3600


def check(executable):
    tests = list(cases())
    raw = ''.join(json.dumps(item) + '\n' for item in tests).encode()
    child = subprocess.run([executable, Path(pkg.__file__).parent / 'locale'], input=raw,
                           stdout=subprocess.PIPE, check=True, timeout=25,
                           env=dict(os.environ, QT_QPA_PLATFORM='offscreen',
                                    **({'QT_QPA_PLATFORM_PLUGIN_PATH': sys.argv[2]} if len(sys.argv) > 2 else {})))
    snapshot, *answers = map(json.loads, child.stdout.splitlines())
    assert snapshot['status'] == 'ok' and snapshot['reason'] is None
    dialog, = snapshot['dialogs']
    assert dialog['active'] and dialog['modality'] == 'ApplicationModal', dialog
    assert dialog['text'] == ['Привет + text', 'log'], dialog
    assert {b['standardButton']: b['role'] for b in dialog['buttons']} == dict(Ok='AcceptRole', Cancel='RejectRole'), dialog
    for request, reply in zip(tests, answers, strict=True):
        try:
            expected = Launcher._request(Reference(), request)
        except ValueError as e:
            expected = dict(error=str(e))
        assert expected == reply, (request, reply, expected)
    print('Visible modal text, hidden fields, button roles and', len(tests), 'launch argument cases passed')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())

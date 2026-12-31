"""Compare read-only mod metadata, path evidence and static image headers."""
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
from pathlib import Path
from random import Random
from struct import pack_into
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_http import pkg

provenance = import_module(pkg.__name__ + '.provenance')
peinfo = import_module(pkg.__name__ + '.peinfo')
vfs = import_module(pkg.__name__ + '.vfsverify')


def cases():
    rows = [dict(modId=12, fileId=34), dict(modId=12, fileId=31)]
    info = dict(installationFile='Straße.ZIP', version='01.00', nexusId=12, gameName='SkyrimSE')
    native = dict(info, installedFiles=rows)
    receipt = dict(schemaVersion=1, archive=r'D:\downloads\STRASSE.zip', nativeMetadata=native)
    for item, limit, files in product(
        (None, '', [], {}, dict(schemaVersion=True), dict(schemaVersion=1.0), dict(schemaVersion='1'), receipt,
         dict(receipt, nativeMetadata=None), dict(receipt, archive='other'),
         *(dict(receipt, nativeMetadata=dict(native, **{key: value})) for key in native
           for value in (None, True, '0', '12', ' ', 0, 12.0, 'x', [{'modId': 1, 'fileId': -1}],
                         [dict(modId=12.0, fileId=34), rows[1]]))),
        (0, 2), (rows, rows[::-1], None, [rows[0]]*2, [12], [dict(modId=True, fileId=1)])):
        q = dict(record=item, limit=limit, files=files, current=info, error='no-source' if files is None else '')
        yield q, provenance.provenance_status(item, info, files, q['error'], limit)
    for raw in ('null', 'false', '[]', '1', '1e500', '[NaN]', '{}', '{"schemaVersion":1.0}', '{"schemaVersion":1}', 'x'):
        try:
            row = provenance.decode_provenance(raw)
            status = provenance.provenance_status(row, {})
        except ValueError:
            row = None
            status = dict(provenance.provenance_status(None, {}), state='malformed', reasons=['invalid-json'])
        yield dict(mode='stored', raw=raw), dict(installProvenance=row, installProvenanceStatus=status)
    for member, origins, moved in product((True, False, None), ([], None, ['Pack'], ['Me', 'Pack'], ['Other']), (False, True)):
        q = dict(mode='origin', before=dict(profile='One'), after=dict(profile='Two' if moved else 'One'),
                 members={'One': member}, sources={'One': origins})
        rows = [vfs.path_observation(p, 'Pack', q['sources'].get(p), q['members'].get(p),
                                     'snapshot-diverged' if moved else None) for p in ('One', 'Two', 'One')]
        snapshot = dict(mappingRechecked=True, state='diverged' if moved else 'no-observed-divergence', nativeAtomic=False,
                        diskAtomic=False, externalWritersTracked=False, unobservedIntermediateChangesPossible=True,
                        observations=dict(before=q['before'], after=q['after']))
        yield q, dict(count=3, mod='Pack', complete=False, files=rows, snapshot=snapshot)
    for rows in ([], [['"\\\\,,', None, 'Пример,', 0], [True, False, '🦊']], [['\ue111', 'x\t\r\n', '\x1b']]):
        yield dict(mode='digest', rows=rows), dict(digest=sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest())


def images():
    rng = Random(4331)
    for machine, dll in product((0x8664, 0x14c, 0xaa64, 1), (True, False)):
        data = bytearray(620)
        data[:2] = b'MZ'
        pack_into('<I', data, 60, 96)
        pack_into('<4sHH12xHHH', data, 96, b'PE\0\0', machine, 1, 224, 0x2000 if dll else 0,
                  0x10b if machine == 0x14c else 0x20b)
        dirs = 120 + (96 if machine == 0x14c else 112)
        pack_into('<I8xII', data, dirs-4, 2, 0x3000, 60)
        pack_into('<III', data, 120+224+12, 0x3000, 116, 500)
        pack_into('<I', data, 512, 0x3040)
        data[564:572] = b'test.dll'
        yield data, not dll
        yield data, dll
        for n in [0, 2, 59, 61, 63, 64, 97, 100, 110, 121, 122, 379, 384, 519, 524, 550, 570]:
            yield data[:n], dll
        for n in (60, 96, 102, 116, 120, dirs-4, dirs+8, dirs+12, 356, 360, 364, 512, 520, 564, 568):
            for v in (0, 1, 0xffffffff, rng.getrandbits(32)):
                test = data.copy()
                pack_into('<I', test, n, v)
                yield test, dll


def main(executable):
    tests = list(cases())
    for data, dll in images():
        try:
            expected = peinfo.headers(data, dll=dll)
        except UnicodeError:
            expected = dict(error='Invalid import name')
        except ValueError as error:
            expected = dict(error=str(error))
        tests.append((dict(mode='pe', data=data.hex(), dll=dll), expected))
    raw = ''.join(json.dumps(item) + '\n' for item, _ in tests).encode()
    replies = subprocess.run([executable], input=raw, stdout=subprocess.PIPE, check=True, timeout=30)
    for (item, result), data in zip(tests, replies.stdout.splitlines(), strict=True):
        observed = json.loads(data)
        assert result == observed, (str(item)[:160], result, observed)
    print(len(tests), 'receipts, provider observations, order digests and image headers match Python')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())

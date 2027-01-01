"""Exercise both VFS enumerators with full credentials on the disposable MO2."""
import csv
from pathlib import Path
from hashlib import sha256
from urllib.parse import urlencode


def check(base, request, reader):
    output = base.parent / 'exports' / 'virtual'
    assert base.name in ('native-test-se', 'native-test-vr') and base.resolve() == base and not output.exists()
    reader('vfsexport', {}, 403)
    request('vfsexport', {'path':'../plugins', 'outDir':str(output)}, 400)
    expected = {}
    for leaf in ('override.txt', 'тест.txt'):
        name = 'BridgeNative\\' + leaf
        providers = request('origins?' + urlencode({'path':name}))['origins']
        assert len(providers) >= 2
        expected[name.lower()] = [providers[0], '', '|'.join(providers)]

    def run(**params):
        result = request('vfsexport', dict(outDir=str(output), **params))
        assert result['complete'] and not result['partial'] and not result['errors'], result
        assert result['archiveInventoryComplete'] is None and result['contested'] >= 2
        path = Path(result['csv'])
        assert path.resolve() == path and path.parent == output
        with path.open(encoding='utf8', newline='') as f:
            rows = list(csv.reader(f, delimiter=';'))
        assert rows[0] == ['rel', 'winner', 'archive', 'providers']
        assert len(rows)-1 == result['files']
        files = {name.lower(): fields for name, *fields in rows[1:]}
        for name, row in expected.items():
            assert files.get(name) == row, (name, files.get(name), row)
        return result, files

    child, rows = run(path='BridgeNative')
    assert child['how'] == 'walk' and child['files'] == 2 and child['archiveOriginCoverage'] == 'reported'
    assert rows == expected and sha256(b'BridgeNative').hexdigest()[:16] in child['csv']
    tree, first = run()
    assert tree['how'] == 'virtualFileTree' and tree['archiveOriginsUnknown'] == tree['files']
    assert tree['archiveOriginCoverage'] == 'unknown'
    walk, second = run(legacyWalk=True)
    assert walk['how'] == 'walk' and walk['archiveOriginCoverage'] == 'reported'
    assert set(first) == set(second), (len(first),len(second),sorted(set(first)^set(second))[:10])
    differences = [path for path, row in first.items() if row[0] != second[path][0] or row[2] != second[path][2]]
    assert not differences, (len(differences), [(n,first[n],second[n]) for n in differences[:3]])
    assert tree['csv'] == walk['csv'] and tree['csv'] != child['csv']
    print('VFS export subtree + tree + direct walk, explicit archive coverage, rows', len(rows), len(first), flush=True)

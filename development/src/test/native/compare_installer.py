"""Compare native installer paths and historical evidence to the original engine."""
from importlib import import_module
from pathlib import Path
from random import Random
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_http import pkg

pkg.i18n.set_language('en')
archives = import_module(pkg.__name__ + '.archives')
removal = import_module(pkg.__name__ + '.modremoval')


def mapping(a='Folder/Foo', b='Scripts/Foo.pex'):
    return {'source': a, 'destination': b}


def cases():
    for files in (None, [], False, {}, [1], [None], [dict(mapping(), extra=True)],
                  [mapping(), mapping(b='scripts')], [mapping(), mapping(b=r'SCRIPTS\foo.pex')],
                  [mapping(), mapping(b='scripts/BAR.pex')], [mapping(), mapping(b='x/Fomod/y')],
                  [mapping(b='straße'),mapping(b='STRASSE')]):
        yield dict(files=files)
    for token in ('', None, 10, True, '.', '..', r'C:\Ads', '//server/x', 'a/', 'a//b', 'NUL.esp',
                  'Fu\\..\\7', 'A\x00', 'NUL ', 'lpt².dat', 'CONin$.txt', 'a:/b', 'X/Y ', 'Nul .file',
                  '子/新規é.txt', 'a. ', 'x/.hidden', 'COM1/test', 'meta.ini', 'd/MEta.INI/a',
                  'fomod', 'INI TWEAKS/foo', 'Data/FOMOD/info.xml', 'fomod/ModuleConfig.xml',
                  'fomod/Script.cs', 'fomod/picture.png', 'x.y/z'):
        yield dict(files=[mapping(a=token)])
        yield dict(files=[mapping(b=token)])
    rng = Random(78124)
    for _ in range(400):
        parts = [''.join(rng.choices('AbБвÜ.&x\\* %$1239', k=rng.randrange(1,20))) for _ in range(3)]
        yield dict(files=[mapping(parts[0],parts[1]),mapping(parts[0],parts[2])])
    good = dict(schemaVersion=1, selection=dict(options=['1.0.0']), fomod=['x'], files=[mapping()],
                archiveSha256='A5'*32)
    for change in ({},dict(selection={}),dict(selection=[],fomod=[]),dict(fomod=None),
                   dict(archiveSha256='-0'*32),dict(schemaVersion=2),dict(files=[mapping(a='..')]),
                   dict(files=[]),dict(files=[dict(mapping(),sha256='1'*64)])):
        for keep in (True, False):
            for state in ('metadata-match','unknown'):
                card = dict(mod='Tool',archivePath='archive.7z',installProvenance=dict(good, **change),
                            installProvenanceStatus=dict(state=state))
                yield dict(card=card, keep=keep)


def expected(row):
    if 'card' in row:
        return removal.removal_reversal(row['card'], row['keep'])
    try:
        return dict(files=archives.selection_mappings(row['files']))
    except archives.SelectionError as exc:
        return dict(reason=exc.reason, index=exc.index)


def check(tool):
    tests = list(cases())
    raw = ''.join(json.dumps(row,allow_nan=False)+'\n' for row in tests).encode()
    output = subprocess.run([tool],input=raw,stdout=subprocess.PIPE,check=True,timeout=45).stdout
    for test, result in zip(tests,output.splitlines(),strict=True):
        reference = expected(test)
        assert reference == json.loads(result), (test,reference,result)
    print(len(tests),'installer path and reversal checks passed')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())

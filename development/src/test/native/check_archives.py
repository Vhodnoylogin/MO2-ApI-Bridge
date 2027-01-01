"""Exercise the native preflight with real 7-Zip and no running MO2."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import os
import subprocess
import sys


def digest(raw):
    return sha256(raw).hexdigest()


@contextmanager
def client(tool, temp):
    locale = Path(__file__).resolve().parents[2]/'main/plugin_mo2aibridge/locale'
    kwargs = dict(env=dict(os.environ, TMP=str(temp), TEMP=str(temp)), creationflags=subprocess.CREATE_NO_WINDOW)
    with subprocess.Popen([tool, locale], stdin=subprocess.PIPE, stdout=subprocess.PIPE, **kwargs) as p:
        def request(**row):
            p.stdin.write((json.dumps(row) + '\n').encode())
            p.stdin.flush()
            result = json.loads(p.stdout.readline())
            assert not list(temp.glob('mo2aibridge-unpack-*'))
            return result
        try:
            yield request
        finally:
            p.stdin.close()
            assert p.wait(timeout=8) == 0


def technical(read):
    def listing(record, props='Type = 7z'):
        return f'7z\n--\n{props}\n\n----------\n{record}\n'
    member = 'Path = file\nSize = 32\nBlock = '
    for end in ('\r\n', '\n'):
        text = listing(member+'\n\nPath = folder\nAttributes = D\nBlock = ').replace('\n',end)
        assert read(listing=text) == {'members':{'file':'file'}}
    bad = [listing(member, props) for props in
           ('Type = Rar','Type = Rar5\nMultivolume = +','Type = 7z\nEncrypted = +',
            'Volumes = 2','Type = 7z\nType = Zip','Multivolume = +')]
    bad += [listing(member+'\n'+field) for field in
            ('Size = 0','Encrypted = +','Alternate Stream = +','Split Before = +','Split After = +',
             'Symbolic Link = secret','Hard Link = secret','Copy Link = other', 'Attributes = A lrwxr-xr-x',
             'Attributes = L', 'Anti = +', '\nPath = file/nested', '\nPath = FILE','badline')]
    bad += [listing('Path = '+path) for path in
            ('../a','C:/secret','file:stream',r'\\a\b','con.txt','bad.','fomod/ModuleConfig.xml',
             'fomod/ModuleConfig.xml\nSize = 2000001')]
    for text in bad:
        assert read(listing=text) == {'rejected': True}, text
    return 2 + len(bad)


def archive_tests(read, path):
    payload = b'first'
    xml = b'<config><moduleName>Native</moduleName><requiredInstallFiles><file source="Data/test.bin" destination="Scripts/b.bin"/></requiredInstallFiles></config>'
    def make(data):
        with ZipFile(path, 'w') as z:
            z.writestr('FoMod/ModuleConfig.xml',xml)
            z.writestr('Data/test.bin',data)
            z.writestr('данные/имя файла.txt','other')
            z.writestr('not selected.txt','no')
        return digest(path.read_bytes())
    initial = make(payload)
    # Downloads can be shared between installations by NTFS name.
    alias = path.with_name('other-name.zip')
    alias.hardlink_to(path)
    request = dict(archive=str(path))
    options = read(**request,discover=True,route='/fomod/options')
    assert options.get('extracted') == 1 and options['archiveSha256'] == initial, options
    assert options['configs'][0]['name'] == 'Native'
    assert read(**request,route='/fomod/validate',options=[]) == {'rejected':True}
    request.update(archiveSha256=initial)
    valid = read(**request,route='/fomod/validate',options=[])
    assert valid.get('valid') and valid['extracted'] == 0, valid
    plan = read(**request,route='/fomod/plan',selection=valid['selection'])
    assert plan.get('resolved') and plan['extracted'] == 0, plan
    assert read(**request,files=plan['files']) == {'rejected':True}
    selection = dict(selection=plan['selection'],files=plan['files'])
    receipt = read(**request,**selection)
    assert receipt.get('extracted') == 1 and receipt['files'][0]['sha256'] == digest(payload),receipt
    assert receipt['fomod'] == [dict(path='FoMod/ModuleConfig.xml',sha256=digest(xml))]
    assert read(**request,**selection) == dict(receipt,extracted=0)
    selection['files'].append(dict(source='Данные/Имя файла.txt',destination='data/other.txt'))
    extended = read(**request,**selection)
    assert extended.get('extracted') == 1 and extended['files'][1]['sha256'] == digest(b'other'),extended
    before = path.stat()
    new = make(b'other')
    assert digest(alias.read_bytes()) == new
    os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns))
    assert path.stat().st_size == before.st_size
    assert read(**request,**selection) == {'rejected':True}
    request.update(archiveSha256=new)
    changed = read(**request,**selection)
    assert changed.get('extracted') == 3 and changed['files'][0]['sha256'] == digest(b'other'),changed
    selection['files'][0]['source'] = 'missing'
    assert read(**request,**selection) == {'rejected':True}
    path.unlink()
    assert read(**request,discover=True,route='/fomod/options') == {'rejected':True}


if __name__ == '__main__':
    tool = Path(sys.argv[1]).resolve()
    with TemporaryDirectory(dir=tool.parent) as work, client(tool,Path(work)) as send:
        count = technical(send)
        archive_tests(send,Path(work)/'Тест [1] 7-zip.zip')
        print(count,'technical listing checks, real Unicode ZIP, incremental extraction and changed input passed')

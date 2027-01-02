"""Exercise the native preflight with MO2 libraries and no running MO2."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo
from base64 import b64decode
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



def formats(read, temp):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from test_rar_archives import FORMATS
    def probe(path):
        return read(archive=str(path), discover=True, route='/fomod/options')
    for name, make in FORMATS:
        path = temp / (name + '.rar')
        path.write_bytes(make())
        result = probe(path)
        assert result.get('extracted') == 1, (name,result)
        path.write_bytes(make(multivolume=True))
        assert probe(path) == {'rejected':True}, name
    # Self-authored 7z fixtures containing just fomod/ModuleConfig.xml.
    # The second one has an encrypted payload. No external archiver in this test.
    path = temp / 'simple.7z'
    path.write_bytes(b64decode('N3q8ryccAATMsDqJiQAAAAAAAAAgAAAAAAAAAHEiy/XgAC4AJV0AHhjJ5wxhiBwkqer5qxnaxqfB3hCli66w4vaoxfoVNRUPDEsAAAAAAIEzB64P0NNtfJ8/R0EED3EM/0ztU/wVotVqi+yAX+av2uafAJGvnGo/nj0axkpzyIEBnlIhWer6nnlpwwuVK87665xnE9xvF/kkOUU1sjpyPm0zrQ/d/7YxABcGLQEJXAAHCwEAASMDAQEFXQAQAAAMegoB6t68cgAA'))
    assert probe(path)['configs'][0]['name'] == 'Small'
    path.write_bytes(b64decode('N3q8ryccAASmJAFbowAAAAAAAAAhAAAAAAAAAK9IN1OjMDkJg4kNq2Jqhw4oz2e6mTJKf8cn36biioo0//0p/A2yH9Ba9dqJjjDh9A2jmloAAIEzB64P0QDUPKCKabDjxAD69FhUvf4q2tsh+1hSsVyCTeZLAt1fKk/xNNrT2Jde6n9EP7KD/L8+eSBhxvUeTZjpRLLQQlzGb3LpVuqpOniYiNHr2xvzKa99AfMzeWS/3L5pF6kWPn8l39zcOf9BCAAAFwYwAQlzAAcLAQABIwMBAQVdABAAAAyAigoB3LzQ7wAA'))
    assert probe(path) == {'rejected':True}
    path = temp / 'file.zip'
    config = 'fomod/ModuleConfig.xml'
    with ZipFile(path,'w') as z:
        info = ZipInfo('Data/native.bin')
        info.create_system = 0
        info.external_attr = 0x420
        z.writestr(info,b'ordinary stream')
    reply = read(archive=str(path),archiveSha256=digest(path.read_bytes()),
                 files=[dict(source=info.filename,destination='native.bin')])
    assert reply.get('files',[{}])[0].get('sha256') == digest(b'ordinary stream'),reply
    for names in [('a','A'), ('file','file/other'), ('../a',),('C:/a',),('file:stream',),
                  ('bad.',),('con.txt',),('link',),('junction/',),('big',),('a/../x',), ('/abs',),
                  ('a\\b','A/b'),('NUL.dat',),('same/','Same',)]:
        with ZipFile(path,'w') as z:
            xml = b'<config><moduleName>Small</moduleName></config>'
            z.writestr(config,xml if names != ('big',) else xml + b' '*2000001)
            for name in names:
                info = ZipInfo(name)
                if name == 'junction/':
                    info.create_system = 0
                    info.external_attr = 0x410
                if name == 'link':
                    info.create_system = 3
                    info.external_attr = 0o120777 << 16
                z.writestr(info,b'target')
        assert probe(path) == {'rejected':True}, names
    print('RAR4, RAR5, 7z, volume, password, link, collision, XML and path checks passed')

if __name__ == '__main__':
    tool = Path(sys.argv[1]).resolve()
    with TemporaryDirectory(dir=tool.parent) as work, client(tool,Path(work)) as send:
        formats(send,Path(work))
        archive_tests(send,Path(work)/'Тест [1] 7-zip.zip')
        print('Real Unicode ZIP, incremental extraction and changed input passed')

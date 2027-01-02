"""Install only the verified extension ZIP in a disposable folder, with no MO2 on PATH."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
sys.path.insert(0,str(ROOT/'development/tools'))
from pack_vortex import APP, CORE_SHA, EXT, GUIDES, QT, SOURCE_SHA, text


def sha(path):
    with path.open('rb') as stream:
        return file_digest(stream,'sha256').hexdigest()


def unpack(archive, folder):
    version=json.loads(text(EXT/'info.json'))['version']
    assert archive.name == f'vortex-bridge-{version}-windows-x64.zip'
    docs=('README.md','README.ru.md','NOTICE.md','AGENTS.md','API.md')
    adapter=('index.js','info.json','snapshot.js')
    names={'LICENSE','LICENSES/LGPL-3.0-only.txt','LICENSES/GPL-3.0-only.txt','manifest.json',
           'LICENSES/QtCore-ThirdParty.txt','bin/Qt6Core.dll','bin/vortex-bridge.exe',*docs,*adapter}
    with zipfile.ZipFile(archive) as package:
        assert sorted(package.namelist())==sorted(names)
        package.extractall(folder)
    pins=json.loads((folder/'manifest.json').read_bytes())
    assert pins['version']==version and pins['component']=='vortex-bridge'
    assert pins['sha256']=={name:sha(folder/name) for name in names-{'manifest.json'}}
    assert sha(archive.with_name(QT+'.tar.xz'))==SOURCE_SHA
    assert b'University of Cambridge' in (folder/'LICENSES/QtCore-ThirdParty.txt').read_bytes()
    assert pins['sha256']['bin/Qt6Core.dll']==CORE_SHA
    assert pins['sha256']['bin/vortex-bridge.exe']==sha(APP/'vortex-bridge.exe')
    for name in docs:
        assert (folder/name).read_bytes()==text(GUIDES/name)
    for name in adapter:
        assert (folder/name).read_bytes()==text(EXT/name)
    assert (folder/'LICENSE').read_bytes()==text(ROOT/'LICENSE')
    manual=(folder/'API.md').read_text('utf8')
    guide=(folder/'AGENTS.md').read_text('utf8')
    for keyword in ('--file','--view','vortex-bridge/report/1',
                    'vortex-bridge-inspect','deploymentComplete','capturedAt','managerRechecked'):
        assert keyword in manual
    assert 'MO2 ticket' in guide and 'Vortex Bridge' in guide
    return pins


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('node',type=Path)
    args=parser.parse_args()
    node=args.node.resolve(strict=True)
    version=json.loads(text(EXT/'info.json'))['version']
    bundle=ROOT/'target/vortex-packages'/f'vortex-bridge-{version}-windows-x64.zip'
    system=Path(os.environ['SystemRoot'])
    with tempfile.TemporaryDirectory(dir=ROOT/'target',prefix='vortex-отчёт-') as temp:
        base=Path(temp)
        installed=base/'private extension'
        pins=unpack(bundle,installed)
        image=installed/'bin/vortex-bridge.exe'
        env=dict(os.environ,PATH=os.pathsep.join(map(str,[system/'System32',system])),
                 TEMP=str(base),TMP=str(base))
        def run(*args):
            subprocess.run(args,check=True,timeout=150,cwd=base,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        for script in ('extension.js','host.js'):
            run(node,HERE/script,installed)
        run(sys.executable,'-I','-B','-X','utf8',HERE/'check.py',image)
        current={p.relative_to(installed).as_posix():sha(p) for p in installed.rglob('*') if p.is_file()}
        assert current.pop('manifest.json') and current==pins['sha256']
        assert json.loads((installed/'manifest.json').read_bytes())==pins
        print(sha(bundle),len(current)+1,'files, fresh install on system PATH, repository instructions and clean exit OK')


if __name__=='__main__':
    main()

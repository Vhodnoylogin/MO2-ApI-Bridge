"""Exercise archive selection only on an offline, disposable MO2 instance."""
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zipfile import ZipFile
import sys

PROFILE = 'Bridge Native'
ARCHIVE = 'Файл для теста [1].zip'
REQUIRED = 'Fixture Parent.esp'
OTHER = 'Fixture Child.esp'
PAYLOAD = 'Root/Data/Тест.txt'
XML = f'''<config>
<moduleName>Fixture</moduleName>
<moduleDependencies operator="And">
  <fileDependency file="{REQUIRED}" state="Active"/>
  <fileDependency file="{OTHER}" state="Inactive"/>
  <fileDependency file="Absent.esp" state="Missing"/>
</moduleDependencies>
<requiredInstallFiles><file source="Data/Тест.txt" destination="Scripts/Тест.txt"/></requiredInstallFiles>
</config>'''.encode()


def seed(base):
    from check_plugin_edits import private, plugin
    private(base)
    for name in (REQUIRED,OTHER):
        with (base/'mods/Higher'/name).open('xb') as f:
            f.write(plugin(['Skyrim.esm'],name))
    folder = base/'profiles'/PROFILE
    with (folder/'plugins.txt').open('ab') as f:
        f.write(f'*{REQUIRED}\r\n{OTHER}\r\n'.encode())
    with (folder/'loadorder.txt').open('ab') as f:
        f.write(f'{REQUIRED}\r\n{OTHER}\r\n'.encode())
    with ZipFile(base/'downloads'/ARCHIVE,'x') as out:
        out.writestr('Root/fomod/ModuleConfig.xml',XML)
        out.writestr(PAYLOAD,b'From source')
        out.writestr('Root/Data/Other.txt',b'Excluded')


def sample(base, request, limited, first, disabled):
    from check_changes import idle
    from check_plugin_edits import private
    private(base)
    idle(request,PROFILE)
    expected = dict(expectedProfile=PROFILE,expectedInstance=first['instanceId'],expectedServerBootId=first['serverBootId'])
    source = base/'downloads'/ARCHIVE
    archive = dict(archive=str(source))
    query = 'fomod/options?' + urlencode(archive)
    limited(query,None,403)
    for action in ('validate','plan'):
        limited('fomod/'+action,{},403)
    info = request(query)
    digest = sha256(source.read_bytes()).hexdigest()
    assert info['archiveSha256'] == digest and info['profile'] == PROFILE and Path(info['archive']) == source
    config, = info['configs']
    print('FOMOD dependencies',config['observedPlugins'],flush=True)
    states = {REQUIRED:'Active',OTHER:'Inactive','Absent.esp':None if disabled else 'Missing'}
    assert config['observedPlugins'] == states
    body = dict(archive,**expected,archiveSha256=digest,options=[])
    for change in [dict(options=[1]),dict(archiveSha256='0'*64),dict(expectedProfile='Wrong')]:
        request('fomod/validate',dict(body,**change),400)
    valid = request('fomod/validate',body)
    assert valid['valid'] == (not disabled) and valid['observedPlugins'] == states,valid
    del body['options']
    review = dict(body,selection=valid['selection'])
    result = request('fomod/plan',review)
    assert result['observedPlugins']==states and result['resolved']==(not disabled),result
    assert result['files'] == ([] if disabled else [dict(source=PAYLOAD,destination='Scripts/Тест.txt')]),result
    request('fomod/plan',dict(review,profile='Another'),400)
    assert sha256(source.read_bytes()).hexdigest() == digest
    print('FOMOD archive, plan, stale profile, digest, role and plugin states OK',flush=True)
    return result



def preview(base,request,limited,first,result):
    from check_changes import idle
    idle(request,PROFILE)
    name = 'Bridge Selected Тест'
    dest = base/'mods'/name
    params = dict(expectedProfile=PROFILE,expectedInstance=first['instanceId'],expectedServerBootId=first['serverBootId'])
    data = dict(params,archive=result['archive'],archiveSha256=result['archiveSha256'],name=name,
                selection=result['selection'],files=result['files'])
    target = 'install/target?'+urlencode(dict(name=name))
    limited(target,None,403)
    for route in ('install/preview','install/verify','install'):
        if route == 'install' and 'installBackends' not in first['capabilities']:continue
        limited(route,{},403)
    reply = request(target)
    assert reply.get('ready') and Path(reply['path']) == dest,reply
    assert request('install/target?name=Higher')['refusal']['reason'] == 'target-exists'
    for extra in [dict(selection={}),dict(archiveSha256='1'*64),dict(name='Higher'),
                  dict(archive=str(base/'bridge-probe.exe')),dict(archive=r'\\drive\input\File.zip'),
                  dict(files=[dict(source=PAYLOAD,destination='../x')]),dict(native=False),dict(mode='replace')]:
        rejected=request('install/preview',dict(data,**extra))
        assert not rejected['ready'] and rejected['refusal'] and not dest.exists(),rejected
    assert request('install/verify',data)['refusal']['reason'] == 'target-unavailable'
    reply = request('install/preview',data)
    assert reply.get('ready') and not dest.exists() and reply['readOnly'],reply
    evidence = reply['selectionEvidence']
    assert evidence['files'] == [dict(data['files'][0],sha256=sha256(b'From source').hexdigest(),bytes=11)]
    assert evidence['fomod']==[dict(path='Root/fomod/ModuleConfig.xml',sha256=sha256(XML).hexdigest())]
    assert reply['extractedMembers']==1
    repeat = request('install/preview',data)
    assert repeat['extractedMembers']==0 and repeat['ready'] and not repeat['scratchWrites']
    assert repeat['suppliedSelectionSha256']==reply['suppliedSelectionSha256']
    print('Preview, payload, 8 refusals, no destination created and no duplicate extraction OK',flush=True)
    return data

def run(base,pid,port,token,variant):
    from check_host import call
    full = token.read_text('ascii')
    reader = (token.parent/('research-' + token.name)).read_text('ascii')

    def request(route,body=None,expected=200):
        return call(port,full,route,body,expected)
    def limited(route,body=None,expected=200):
        return call(port,reader,route,body,expected)
    first = request('session?include=ping')
    assert first['mo2Pid'] == pid and first['ping']['profile'] == PROFILE
    assert Path(first['profilesPath']) == base/'profiles'
    result = sample(base,request,limited,first,'disabled' in variant)
    if variant.startswith('install'):
        data = preview(base,request,limited,first,result)
    return result


if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).parent))
    if sys.argv[1] == '--seed':
        seed(Path(sys.argv[2]))
    else:
        run(Path(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]),Path(sys.argv[4]),sys.argv[5])

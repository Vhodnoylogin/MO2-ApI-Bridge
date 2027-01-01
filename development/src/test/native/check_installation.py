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


def seed(base,with_ids=False,initial_archives=True):
    from check_plugin_edits import private, plugin
    private(base)
    for name in (REQUIRED,OTHER):
        with (base/'mods/Higher'/name).open('xb') as f:
            f.write(plugin(['Skyrim.esm'],name))
    folder = base/'profiles'/PROFILE
    if initial_archives:
        # The host replaces archives.txt via SafeWriteFile. A first save
        # without any previous file can invoke Windows Shell in MO2 2.5.2.
        with (folder/'archives.txt').open('xb'):
            pass
    with (folder/'plugins.txt').open('ab') as f:
        f.write(f'*{REQUIRED}\r\n{OTHER}\r\n'.encode())
    with (folder/'loadorder.txt').open('ab') as f:
        f.write(f'{REQUIRED}\r\n{OTHER}\r\n'.encode())
    with ZipFile(base/'downloads'/ARCHIVE,'x') as out:
        out.writestr('Root/fomod/ModuleConfig.xml',XML)
        out.writestr(PAYLOAD,b'From source')
        out.writestr('Root/Data/Other.txt',b'Excluded')
    if with_ids:
        game = 'SkyrimSE' if base.name.endswith('-se') else 'SkyrimVR'
        with (base/'downloads'/(ARCHIVE+'.meta')).open('xb') as out:
            out.write(('[General]\r\ngameName='+game+'\r\nmodID=85110\r\nfileID=75431\r\nversion=1.2.3.0\r\n'
                       'installed=false\r\nuninstalled=false\r\ncustom=private-test\r\n').encode())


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
    initialized = (base/'profiles'/PROFILE/'archives.txt').is_file()
    assert reply['profileArchiveListPresent'] == initialized
    assert request('install/target?name=Higher')['refusal']['reason'] == 'target-exists'
    for extra in [dict(selection={}),dict(archiveSha256='1'*64),dict(name='Higher'),
                  dict(archive=str(base/'bridge-probe.exe')),dict(archive=r'\\drive\input\File.zip'),
                  dict(files=[dict(source=PAYLOAD,destination='../x')]),dict(native=False),dict(mode='replace')]:
        rejected=request('install/preview',dict(data,**extra))
        assert not rejected['ready'] and rejected['refusal'] and not dest.exists(),rejected
    assert request('install/verify',data)['refusal']['reason'] == 'target-unavailable'
    reply = request('install/preview',data)
    assert reply.get('ready') and not dest.exists() and reply['readOnly'],reply
    assert reply['profileArchiveListPresent'] == initialized
    assert (base/'profiles'/PROFILE/'archives.txt').is_file() == initialized
    evidence = reply['selectionEvidence']
    assert evidence['files'] == [dict(data['files'][0],sha256=sha256(b'From source').hexdigest(),bytes=11)]
    assert evidence['fomod']==[dict(path='Root/fomod/ModuleConfig.xml',sha256=sha256(XML).hexdigest())]
    assert reply['extractedMembers']==1
    repeat = request('install/preview',data)
    assert repeat['extractedMembers']==0 and repeat['ready'] and not repeat['scratchWrites']
    assert repeat['suppliedSelectionSha256']==reply['suppliedSelectionSha256']
    print('Preview, payload, 8 refusals, no destination created and no duplicate extraction OK',flush=True)
    return data


def apply(base,request,first,data,with_ids):
    from check_changes import idle
    from uuid import uuid4
    import json
    from check_plugin_edits import private
    private(base)
    target = base/'mods'/data['name']
    assert not target.exists()
    invalid = dict(data,archiveSha256='f'*64)
    request('install',invalid,400)
    assert not target.exists()
    body = dict(data,operationId=uuid4().hex)
    outcome = request('install',body)
    print('Selected install', {k:v for k,v in outcome.items()
          if k in ('error','failureStage','native','files','checks','installationComplete','extractedMembers','reason')},flush=True)
    assert outcome['applied'] and outcome['installationComplete'] and outcome['extractedMembers']==0
    assert set(outcome['checks'].values())=={'verified'}
    assert outcome['native']['progressWindowSuppressed']
    assert outcome['native']['successNoticeSuppressed']
    assert outcome['native']['selectionPrepared'] and outcome['native']['selectedFiles']==1
    assert outcome['native']['nativeStartObserved'] and outcome['native']['installerInvoked']
    assert outcome['operation']['terminal'] and request('install',body) == outcome
    assert outcome['undo'] == dict(route='/mods/remove',body=dict(mod=data['name']))
    idle(request,PROFILE)
    assert target.is_dir() and target.resolve()==target
    dest = target / data['files'][0]['destination']
    assert dest.read_bytes()==b'From source'
    assert {f for f in target.rglob('*') if f.is_file()} == {dest,target/'meta.ini'}
    assert b'private-test' not in json.dumps(outcome).encode()
    request('install',dict(body,operationId=uuid4().hex),400)
    audit = dict(data,originalOperationId=outcome['operation']['id'])
    def verify():
        result = request('install/verify',audit)
        assert result.get('accepted') and result['originalOperation']['referenceAvailable'],result.get('refusal')
        assert result['originalOperation']['outcome']['installationComplete'] and result['originalOperationUnchanged']
        assert result['extractedMembers']==0 and not result['scratchWrites']
        return result
    result = verify()
    checks = {row['check']:row['state'] for row in result['checks']}
    print('Source IDs',with_ids,'audit',result['verified'],checks,flush=True)
    assert result['verified'] == with_ids and checks['payload-hashes']=='verified'
    assert checks['source-identity']==('verified' if with_ids else 'unavailable')
    assert checks['download-sidecar']==checks['native-download-row']=='verified'
    assert result['downloadObservation']['nativeRefreshInvoked'] is False
    assert b'private-test' not in json.dumps(result).encode()
    original = dest.read_bytes()
    try:
        dest.write_bytes(b'Bad payload')
        altered = verify()
        assert not altered['verified'] and next(row for row in altered['checks']
                if row['check']=='payload-hashes')['mismatches']==[data['files'][0]['destination']]
    finally:
        dest.write_bytes(original)
    assert verify()['verified'] == with_ids
    marker = dest.with_name('ExtraFile.txt')
    with marker.open('xb') as stream:stream.write(b'Unrecorded')
    try:
        changed = verify()
        assert not changed['verified']
        assert next(row for row in changed['checks'] if row['check']=='payload-inventory')['extraCount']==1
    finally:
        assert marker.resolve()==marker and marker.read_bytes()==b'Unrecorded'
        marker.unlink()
    assert verify()['verified']==with_ids
    card = request('mod?'+urlencode(dict(name=data['name'])))
    assert card['installProvenance']==outcome['installProvenance']
    print('Replay, exact source, current payload, additional file, provenance and existing target guard OK',flush=True)

def run(base,pid,port,token,variant):
    from check_host import call
    full = token.read_text('ascii')
    reader = (token.parent/('research-' + token.name)).read_text('ascii')

    import ctypes
    import time
    tick = ctypes.windll.kernel32.GetTickCount
    tick.restype = ctypes.c_uint
    calls = []
    def request(route,body=None,expected=200):
        started = tick()
        try:
            return call(port,full,route,body,expected)
        finally:
            calls.append((started,tick(),route.split('?')[0]))
    def limited(route,body=None,expected=200):
        return call(port,reader,route,body,expected)
    first = request('session?include=ping')
    assert first['mo2Pid'] == pid and first['ping']['profile'] == PROFILE
    assert Path(first['profilesPath']) == base/'profiles'
    from check_foreground import foreground
    from check_changes import idle
    idle(request,PROFILE)
    from check_foreground import foreground_process as active, background_organizer
    with foreground(pid) as control:
        time.sleep(2)
    print('Idle activation control',control,flush=True)
    if 'min' in variant:
        print('External window available',background_organizer(pid),flush=True)
    from contextlib import nullcontext
    from check_foreground import test_window
    with test_window(pid) if 'probe' in variant else nullcontext():
        return observe(base,pid,variant,request,limited,first,calls,tick,active,foreground)


def observe(base,pid,variant,request,limited,first,calls,tick,active,foreground):
    import time
    previous = active()
    wall = time.time_ns()//1000000
    origin = tick()
    with foreground(pid) as focus:
        result = sample(base,request,limited,first,'disabled' in variant)
        if variant.startswith('install'):
            data = preview(base,request,limited,first,result)
            if 'apply' in variant:
                apply(base,request,first,data,'ids' in variant)
    archive_file=base/'profiles'/PROFILE/'archives.txt'
    changed=archive_file.stat().st_mtime_ns//1000000-wall+origin if archive_file.exists() else None
    print('WinEvent foreground activations',focus,'archives.txt written',changed,
          'external focus',previous not in (0,pid),'unchanged',previous==active(),flush=True)
    for stamp,*_ in focus:
        print('Requests near activation',[(a-stamp,b-stamp,k) for a,b,k in calls
              if a-stamp<=100 and b-stamp>=-250],flush=True)
    assert not focus,focus
    return result


if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).parent))
    if sys.argv[1] == '--seed':
        variant = sys.argv[3] if len(sys.argv)>3 else ''
        seed(Path(sys.argv[2]),'ids' in variant,'fresh' not in variant)
    else:
        run(Path(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]),Path(sys.argv[4]),sys.argv[5])

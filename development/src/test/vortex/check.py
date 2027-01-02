"""Black-box tests on private SE and VR layouts. No manager or game is launched."""
from hashlib import sha256
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[4]
MESH = 'meshes/Тест/demo.nif'


def plugin(master=None):
    fields = struct.pack('<4sHfII', b'HEDR', 12, 1.71, 0, 0x800)
    if master:
        name = master.encode() + b'\0'
        fields += struct.pack('<4sH', b'MAST', len(name)) + name
    return struct.pack('<4s5I', b'TES4', len(fields), 0, 0, 0, 0) + fields


def setup(home, game):
    root, stage = home/'game', home/'stage'
    data = root / 'Data'
    data.mkdir(parents=True)
    masters = ['Skyrim.esm','Update.esm','Dawnguard.esm','HearthFires.esm','Dragonborn.esm']
    if game == 'skyrimvr':
        masters.append('SkyrimVR.esm')
    for name in masters:
        (data/name).write_bytes(plugin())
    (data/'Example.esp').write_bytes(plugin('Absent.esm'))
    (data/'unmanaged.txt').write_bytes(b'not from Vortex')
    mods = []
    for name in ('Lower','Higher','Disabled'):
        source = stage / name / MESH
        source.parent.mkdir(parents=True)
        source.write_text(name, encoding='ascii')
        rules = [{'type':'after','other':'Lower'}] if name == 'Higher' else []
        mods.append(dict(id=name,name=name,source=name,enabled=name!='Disabled',type='',rules=rules,overrides=[]))
    (data/MESH).parent.mkdir(parents=True)
    os.link(stage/'Higher'/MESH, data/MESH)
    item = dict(path=MESH,source='Higher',redirected=False,merged=False,time=(data/MESH).stat().st_mtime_ns//1000000)
    method = 'hardlink_activator'
    manifest = dict(instance='test',gameId=game,deploymentMethod=method,sameTarget=True,files=[item])
    return dict(schema='vortex-bridge/input/1', game=game, instance='test',profile='profile-1',profileName='Проверка',
                method=method, pending=False, staging=str(stage), root=str(root), mods=mods, orderKnown=True,
                plugins=[dict(name='Example.esp', enabled=True,deployed=True,native=False,index=0)],
                targets=[dict(type='',path=str(data),manifest=manifest)])


def run(exe, msg, fail=False):
    p = subprocess.run([exe,'--inspect'],input=json.dumps(msg).encode(),capture_output=True,timeout=25)
    if fail:
        assert p.returncode == 1 and not p.stdout and p.stderr, (p.returncode, p.stdout[:200])
        return
    assert not p.returncode and not p.stderr, (p.returncode,p.stderr)
    result = json.loads(p.stdout)
    assert result['profile'] == msg['profile'] and result['game'] == msg['game']
    assert not result['managerRechecked'] and not result['liveVerified']
    return result


def selected(report):
    row, = [x for x in report['files'] if x['path'].casefold() == ('Data/'+MESH).casefold()]
    return row


def compare_mo(home, worker, msg, report, first):
    root = home/'mo2'
    profile = root/'profiles'/'Example'
    profile.mkdir(parents=True,exist_ok=True)
    for directory in ('overwrite','downloads','mods'):
        (root/directory).mkdir(exist_ok=True)
    vr = msg['game'] == 'skyrimvr'
    game = 'Skyrim VR' if vr else 'Skyrim Special Edition'
    game_path = home/'separate'
    if not game_path.exists():
        shutil.copytree(home/'game',game_path)
        (game_path/'Data'/MESH).unlink()
        shutil.copytree(home/'stage',root/'mods',dirs_exist_ok=True)
    (root/'ModOrganizer.ini').write_text(
        f'[General]\ngameName={game}\ngamePath={game_path.as_posix()}\nselected_profile=Example\n',encoding='utf8')
    modlist = '+Higher\n+Lower\n' if first == 'Higher' else '+Lower\n-Higher\n'
    (profile/'modlist.txt').write_text(modlist+'-Disabled\n')
    (profile/'plugins.txt').write_text('*Example.esp\n')
    order = 'Skyrim.esm\nUpdate.esm\nDawnguard.esm\nHearthFires.esm\nDragonborn.esm\n'
    (profile/'loadorder.txt').write_text(order+('SkyrimVR.esm\n' if vr else '')+'Example.esp\n')
    roots = dict(instance=str(root), profiles=str(root/'profiles'),mods=str(root/'mods'),overwrite=str(root/'overwrite'))
    def frames(mode,**kw):
        message = dict(instance=str(root), roots=roots, request=dict(mode=mode,profile='Example',**kw))
        p = subprocess.run([worker],input=json.dumps(message).encode()+b'\n',capture_output=True, timeout=20)
        assert p.returncode == 0, (p.returncode,p.stdout[:260],p.stderr[:200])
        return [json.loads(line) for line in p.stdout.splitlines()]
    key = 'Data/'+MESH
    a, = frames('project',paths=[key])
    provider = a['result']['profiles'][0]['selected'][key]['providers'][0]
    assert provider['name'] == selected(report)['winner'] == first
    assert sha256(Path(provider['path']).read_bytes()).hexdigest() == selected(report)['sha256']
    mo = frames('compatibility')[0]['profile']
    vx = report['research']
    for k in ('active','parsed','masters'):
        assert mo['observed'][k] == vx['observed'][k], (k,mo['observed'][k],vx['observed'][k])
    def missing(r):
        return [x for x in r['findings'] if 'absent.esm' in json.dumps(x).lower()]
    assert missing(mo) and missing(mo)==missing(vx), (mo['findings'][:3],vx['findings'][:3])
    print(msg['game'], first, 'independent MO2 projection, SHA-256, plugin order and missing master agree')


def exercise(home, game, exe, worker):
    msg = setup(home,game)
    data, stage = home/'game/Data',home/'stage'
    path = data/MESH
    report = run(exe,msg)
    row = selected(report)
    assert row['winner'] == 'Higher' and row['prediction']['winner']=='Higher' and report['deploymentComplete'], row
    assert len(row['sources'])==3 and row['sources'][0]['enabled'] is False
    assert any('absent.esm' in json.dumps(x).lower() for x in report['research']['findings'])
    if worker:
        compare_mo(home,worker,msg,report,'Higher')
    saved = home/'report.json'
    saved.write_text(json.dumps(report))
    query = lambda name: json.loads(subprocess.check_output([exe,'--file',saved,name],timeout=15))
    assert query(MESH.upper())['file']==row and not query('no-file')['found']
    def test(status, change):
        changed = copy.deepcopy(msg)
        change(changed)
        current = run(exe,changed)
        actual = selected(current)
        assert actual['status']==status and not actual['winner'] and not current['deploymentComplete'], actual
    def manifest(m):
        return m['targets'][0]['manifest']
    def item(m):
        return manifest(m)['files'][0]
    test('pending',lambda v:v.update(pending=True))
    test('pending',lambda v:v.update(pending=None))
    test('inactiveSource',lambda v:v['mods'][1].update(enabled=False))
    test('inactiveSource',lambda v:v['mods'][1].update(overrides=[MESH]))
    test('unboundManifest',lambda v:manifest(v).update(instance='foreign'))
    test('unboundManifest',lambda v:manifest(v).update(sameTarget=False))
    test('unboundManifest',lambda v:manifest(v).update(gameId='another'))
    test('ruleMismatch',lambda v:v['mods'][1]['rules'][0].update(type='before'))
    test('ruleCycle',lambda v:v['mods'][0].update(rules=[dict(other='Higher',type='after')]))
    def one_source_cycle(m):
        m['mods'][0]['overrides'] = [MESH]
        m['mods'][0]['rules'] = [dict(other='Higher',type='after')]
    test('ruleCycle',one_source_cycle)
    def unsupported(m):
        manifest(m)['deploymentMethod'] = m['method'] = 'copy'
    test('unsupportedMethod',unsupported)
    def absent(m):
        m['mods'][1]['source'] = item(m)['source'] = 'Absent'
    test('missingSource',absent)
    for other, expected in [([], 'ambiguous'), ([dict(type='after', other=None)], 'unresolved')]:
        sample=copy.deepcopy(msg)
        sample['mods'][1]['rules']=other
        seen=selected(run(exe,sample))
        assert seen['prediction']['state']==expected and seen['prediction']['winner'] is None
        assert seen['winner']=='Higher' and seen['status']=='verified'
    # A precedence path can include a mod with no file at the disputed path.
    (stage/'Middle').mkdir()
    chain=copy.deepcopy(msg)
    chain['mods'].append(dict(id='Middle',source='Middle',name='Middle',type='',enabled=True,
                              overrides=[],rules=[dict(type='before',other='Higher')]))
    chain['mods'][1]['rules']=[]
    chain['mods'][0]['rules']=[dict(type='before',other='Middle')]
    assert selected(run(exe,chain))['prediction']['winner']=='Higher'
    # Root deployments must stay separate from Data even for identical relative paths.
    root=home/'game'
    source=stage/'RootMod'/MESH
    source.parent.mkdir(parents=True)
    source.write_bytes(b'Root file')
    (root/MESH).parent.mkdir(parents=True)
    os.link(source,root/MESH)
    extra=copy.deepcopy(msg)
    extra['mods'].append(dict(id='RootMod',name='RootMod',source='RootMod',type='root',
                             enabled=True,overrides=[],rules=[]))
    root_manifest=copy.deepcopy(manifest(extra))
    root_manifest['files'][0].update(source='RootMod',time=source.stat().st_mtime_ns//1000000)
    extra['targets'].append(dict(type='root',path=str(root),manifest=root_manifest))
    deployed=run(exe,extra)
    rootrow,=[row for row in deployed['files'] if row['path']=='Root/'+MESH]
    assert rootrow['winner']=='RootMod' and selected(deployed)['winner']=='Higher'
    assert rootrow['sha256']==sha256(b'Root file').hexdigest() and len(rootrow['sources'])==1
    extra['targets'][1]['path']=None
    partial=run(exe,extra)
    assert not partial['deploymentComplete'] and not any(f['path'].startswith('Root/') for f in partial['files'])
    assert {'unsupportedTarget','unknownModType'} <= {i['reason'] for i in partial['issues']}
    test('merged',lambda v:item(v).update(merged=True))
    test('redirected',lambda v:item(v).update(redirected=True))
    test('unknownSource',lambda v:item(v).update(source='other'))
    test('undeclared',lambda v:manifest(v).update(files=[]))
    stamp = item(msg)['time']
    item(msg)['time'] = stamp // 1000 * 1000
    assert selected(run(exe,msg))['winner']=='Higher'
    test('timestampChanged',lambda v:item(v).update(time=(stamp//1000-1)*1000))
    test('timestampChanged',lambda v:item(v).update(time=stamp+1))
    item(msg)['time'] = stamp
    test('ambiguousManifest',lambda v:manifest(v)['files'].append(item(v)))
    for invalid in ('../outside','C:\\outside','NUL','x:ads','a//b','x/..','x.',''):
        changed = copy.deepcopy(msg)
        item(changed)['path'] = invalid
        run(exe,changed,True)
    for reason,mutate in [
        ('unknownPluginState',lambda m:m['plugins'][0].update(enabled=None)),
        ('unverifiedPluginPosition',lambda m:m['plugins'][0].update(index=None)),
        ('unverifiedPluginPosition',lambda m:m['plugins'][0].update(deployed=False)),
        ('unlistedPlugin',lambda m:m.update(plugins=[])),
        ('incompletePluginOrder',lambda m:m.update(orderKnown=False))
    ]:
        other=copy.deepcopy(msg)
        mutate(other)
        partial=run(exe,other)
        assert not partial['deploymentComplete'] and not partial['pluginOrder']['complete']
        assert reason in {i['reason'] for i in partial['issues']}
    # A large snapshot must survive multiple OS pipe reads without truncation.
    big=run(exe,dict(msg,testPadding='z'*1050000))
    assert big==report
    path.unlink()
    test('missing',lambda v:None)
    shutil.copy2(stage/'Higher'/MESH,path)
    test('detached',lambda v:None)
    path.write_bytes(b'change')
    test('modified',lambda v:None)
    path.unlink()
    os.link(stage/'Lower'/MESH,path)
    msg['mods'][1]['enabled']=False
    item(msg).update(source='Lower',time=path.stat().st_mtime_ns//1000000)
    lower = run(exe,msg)
    assert selected(lower)['winner']=='Lower'
    if worker:
        compare_mo(home,worker,msg,lower,'Lower')
    print(game,'rules, disabled and overridden sources, external edits, manifest gaps, CLI and unsafe paths OK')


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('exe',type=Path)
    parser.add_argument('--mo-worker',type=Path)
    options=parser.parse_args()
    for game in ('skyrimse','skyrimvr'):
        with tempfile.TemporaryDirectory(prefix='test-vortex-',dir=ROOT/'target') as home:
            exercise(Path(home),game,options.exe.resolve(),options.mo_worker)

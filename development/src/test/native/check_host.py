"""Drive the actual tools on a reserved, offline native-test-* MO2 fixture.

The owner of the queue ticket starts and stops the host. The final phase
changes only the disposable organizer. No game or shutdown is requested.
"""
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import sys
from time import monotonic, sleep, time_ns
from unittest.mock import patch
from urllib.parse import urlencode


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


observations = []


def call(port, key, route, body=None, status=200):
    start_ms = time_ns() // 1000000
    conn = HTTPConnection('127.0.0.1', port, timeout=50)
    try:
        headers = {'X-Token': key}
        payload = None if body is None else encode(body)
        conn.request('GET' if body is None else 'POST', '/' + route, payload, headers)
        reply = conn.getresponse()
        result = json.loads(reply.read())
        if reply.status != status:
            if route == 'install':
                summary = {k:result.get(k) for k in ('failureStage','error','native','checks','payloadInventory','targetExists')}
                raise AssertionError((route, reply.status, status, summary))
            raise AssertionError((route, reply.status, status, str(result)[:300]))
        return result
    finally:
        conn.close()
        observations.append((start_ms, time_ns() // 1000000, route.partition('?')[0]))


def wait_for(get, seconds=60):
    end = monotonic() + seconds
    while monotonic() < end:
        value = get()
        if value:
            return value
        sleep(.08)
    raise TimeoutError(get)


def check_help(port, key, directory, session):
    caps = session['capabilities']
    assert caps['apiHelp'] == '/help' and caps['agentHelp'] == '/help?topic=agents'
    assert 'GET /help' in caps['researchRoutes']
    reference = call(port, key, 'help')
    assert call(port, key, 'help?topic=api') == reference
    for reply, name in ((reference, 'API.md'), (call(port, key, 'help?topic=agents'), 'AGENTS.md')):
        assert reply['version'] == session['bridgeVersion']
        assert reply['markdown'] == (directory / name).read_text('utf-8')
        assert reply['markdown'].split('\n## ', 1)[1].splitlines()[0] == 'Another MO2 instance blocks launch'
        assert not re.search(r'[\u0400-\u04ff]|pythonUnavailable|researchPython', reply['markdown'])
    for topic in ('topic=unknown', 'topic=agents&topic=api', 'topic=..%2fLICENSE', 'path=API.md'):
        call(port, key, 'help?' + topic, status=400)
    print('API and agent guides from the main archive, fixed topics and access checked', flush=True)

def check_base_only(base, pid, port, key_path):
    """Use the same dedicated fixture with only the primary archive present."""
    assert base.name in ('native-test-se', 'native-test-vr')
    assert key_path.parent == base / 'plugins/mo2aibridge'
    ready = json.loads((base / 'ready.json').read_bytes())
    assert ready['pid'] == pid and ready['installer'] and ready['bridge'] and 'menu' not in ready
    key = key_path.read_text('ascii')
    first = call(port, key, 'session?include=ping')
    assert first['mo2Pid'] == pid and Path(first['profilesPath']) == base / 'profiles'
    assert first['ping']['profile'] == 'Bridge Native'
    cap = first['capabilities']['research']
    assert not cap['installed'] and not cap['available'] and cap['reason'] == 'notInstalled'
    assert cap['manifestSha256'] is None
    check_help(port, key, key_path.parent, first)
    assert call(port, key, 'mods?name=Higher&fields=active')['mods'] == [dict(mod='Higher', active=True)]
    failure = call(port, key, 'research/start', dict(mode='saved'), status=400)
    assert 'notInstalled' in str(failure)
    assert call(port, key, 'research/status?select=summary') == dict(state='idle', terminal=True)
    assert not (key_path.parent / 'research').exists()
    print('Main archive only, plugin menu, installer, HTTP, absent add-on refusal', flush=True)


def run(base, client_root, reference, pid, port, key_path):
    assert base.name in ('native-test-se', 'native-test-vr') and (base / 'portable.txt').is_file()
    sys.path[:0] = [str(client_root.resolve()), str(reference.resolve())]
    import skyrim_autotest
    from skyrim_autotest import research
    from mo2aibridge_research import saved_profiles, worker
    edition = base.name[-2:]
    profile = 'Bridge Native'
    ready = json.loads((base / 'ready.json').read_bytes())
    assert ready['pid'] == pid and Path(ready['base']) == base
    assert ready['bridge'] and ready['installer'] and ready['menu'].startswith('Research'), ready
    assert ready['mo2'].startswith('2.5.2') and ready['qt'] == '6.7.1'
    token = (key_path.parent / ('research-' + key_path.name)).read_text('ascii')
    assert re.fullmatch('research-[a-f0-9]{32}', token)

    def api(route, body=None, expected=200):
        return call(port, token, route, body, expected)

    full = key_path.read_text('ascii')
    first = api('session?include=ping')
    assert first['mo2Pid'] == pid and Path(first['profilesPath']) == base / 'profiles'
    assert first['instanceId'] == sha256(str(base / 'profiles').lower().encode()).hexdigest()
    assert first['ping']['profile'] == profile and first['ping']['busyKnown'] and first['ping']['busy'] is None
    assert first['bridgeBuildSha256'] == sha256((base / 'plugins/mo2aibridge-native.dll').read_bytes()).hexdigest()
    caps = first['capabilities']
    assert caps['guardedMO2Close'] and caps['sessionPing'] and caps['vfsBatchPathLimit'] == 256
    assert caps['research']['available'] and caps['research']['requiresPython'] is None
    manifest = key_path.parent / 'research/manifest.json'
    assert caps['research']['manifestSha256'] == sha256(manifest.read_bytes()).hexdigest()
    check_help(port, token, key_path.parent, first)
    api('api', expected=403)
    api('updates?mod=Higher', expected=403)
    call(port,full,'updates',status=400)
    summary = call(port,full,'updates?mod=Higher&mod=Missing&mod=Lower&mod=Higher')
    assert [item['mod'] for item in summary['mods']] == ['Higher','Missing','Lower','Higher']
    assert [item['verdict'] for item in summary['mods']] == ['NO-NEXUS-ID','ERROR','NO-NEXUS-ID','NO-NEXUS-ID']
    assert summary['via']=='none' and summary['count']==4 and not summary['checked']
    assert summary['unchecked']==0 and not summary['stopped'] and not summary['quota']
    methods = call(port, full, 'api')
    assert {k:len(v) for k,v in methods.items()} == {'IOrganizer':44,'IModList':14,'IPluginList':18,'IProfile':6}
    assert all(v == sorted(set(v)) for v in methods.values())
    assert 'installMod' in methods['IOrganizer'] and 'localSavesEnabled' in methods['IProfile']
    api('window', {}, 403)
    api('operations', expected=403)
    call(port, 'wrong-key', 'session', status=403)
    history = api('events?after=0')
    assert history['serverBootId'] == first['serverBootId'] and history['downloadActivity']['pid'] == pid
    print('HTTP identity, manifest, access; Autotest', skyrim_autotest.__version__, 'hooks', history['hooks'], flush=True)
    target = dict(expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId'],
                  expectedProfile=profile)
    paths = ['BridgeNative/' + p for p in ('тест.txt', 'removed.txt', 'absent.txt', 'override.txt')]
    known = {0: base / 'mods/Higher' / paths[0], 3: base / 'overwrite' / paths[3]}
    pins = [dict(path=p, real=str(known[i]), sha256=sha256(known[i].read_bytes()).hexdigest())
            if i in known else dict(path=p, absent=True) for i, p in enumerate(paths)]
    profiles = api('profiles')
    assert profiles['current'] == profile and profile in profiles['profiles']
    assert Path(profiles['path']) == base / 'profiles'
    api('profile', expected=403)
    for route in ('programs', 'procs', 'windows/modals', 'windows?pid=' + str(pid)):
        api(route, expected=403)
    api('run/preview', {}, expected=403)
    assert caps['qtModalInspection']
    procs = call(port, full, 'procs')
    assert procs == dict(procs=[], running=0, launchedByMO2=[], busy=None, serverBootId=first['serverBootId'])
    assert call(port, full, 'windows/modals') == dict(dialogs=[], status='ok', reason=None)
    own = call(port, full, 'windows?pid=' + str(pid))
    assert own['pid'] == pid and any(w['visible'] and w['class'].startswith('Qt') for w in own['windows'])
    call(port, full, 'windows', status=400)
    apps = call(port, full, 'programs')
    assert apps['profile'] == profile and apps['programs'] and apps['settingsAvailable'], apps
    selected = apps['selectedProgram']
    if selected:
        program, = [p for p in apps['programs'] if p['title'] == selected]
        assert program['visible'] and not program['hidden']
        inferred = call(port, full, 'run/preview', dict(target, binary=selected))
        assert inferred['mode'] == 'title' and inferred['program'] == program and inferred['mayInheritArguments']
        assert not inferred['started'] and inferred['effectiveArguments'] == program['arguments']
    import subprocess
    argv = ['', 'a', 'x y', '"X"', 'path ending \\', 'one\ttwo', 'слово']
    command = dict(target, binary=str(base/'ModOrganizer.exe'), argv=argv, wait='off', cwd=str(base))
    preview = call(port, full, 'run/preview', command)
    assert not preview['started'] and preview['blocked'] is None and not preview['wait'] and preview['timeout'] is None
    assert preview['binaryExists'] and preview['cwdExists'] and preview['mode'] == 'path', preview
    assert preview['effectiveArguments'] == subprocess.list2cmdline(argv) and preview['argv'] == argv
    for bad in (dict(args=[]), dict(argv=[False]), dict(cwd=0), dict(wait='sometimes'),
                dict(wait=True, timeout='NaN'), dict(binary='a\0b'), dict(expectedInstance='other')):
        call(port, full, 'run/preview', dict(command, **bad), status=400)
    assert call(port, full, 'procs') == procs
    print('Idle, dialogs, PID, programs', len(apps['programs']), 'menu', apps['menuMatches'],
          'selection', selected is not None, 'preview and quoting OK', flush=True)
    current = call(port, full, 'profile')
    assert current['current'] and current['source'] == 'MO2' and current['profile'] == profile
    if 'Bridge Проверка' in profiles['profiles']:
        inactive = call(port, full, 'profile?' + urlencode(dict(name='BRIDGE ПРОВЕРКА')))
        assert inactive == dict(profile='Bridge Проверка', current=False, source='settings.ini', localSettings=None, localSaves=True)
    call(port, full, 'profile?name=..', status=400)
    page = api('mod/files?name=Higher&limit=1')
    assert page['complete'] and page['more'] and page['total'] == 2 and len(page['files']) == 1
    last = api('mod/files?name=Higher&offset=1&path=BridgeNative')
    assert last['files'] == ['BridgeNative/тест.txt'] and not last['more']
    api('mod/files?name=Higher&path=../Lower', expected=400)
    assert api('mod/files?name=Higher&path=Missing')['complete'] is False
    assert caps['vfsOriginsOnly'] and caps['modPathAnalysis'] and caps['vfsArchiveOriginCoverage']
    api('mod?name=Higher', expected=403)
    card = call(port, full, 'mod?name=Higher')
    assert card['mod'] == 'Higher' and card['active'] and Path(card['path']) == base/'mods/Higher'
    assert card['snapshot']['state'] == 'no-observed-divergence'
    assert card['installProvenanceStatus']['state'] == 'absent', card['installProvenanceStatus']
    info = call(port, full, 'analyze?name=Higher')
    assert info['complete'] and info['files'] == 2 and info['inventoryComplete']
    assert info['card']['path'] == card['path'] and info['snapshot']['state'] == 'no-observed-divergence'
    assert info['sample'] == sorted(str(Path(paths[i])) for i in (0, 3))
    clashes = info['conflicts']
    assert (clashes['attempted'], clashes['contested'], clashes['winsCount'], clashes['losesCount']) == (2, 2, 1, 1), clashes
    assert clashes['wins'][0]['file'] == str(Path(paths[0])) and clashes['loses'][0]['file'] == str(Path(paths[3]))
    assert call(port, full, 'mod/conflicts?name=Higher&path=BridgeNative')['conflicts'] == clashes
    light = call(port, full, 'analyze?name=Higher&conflicts=0&limit=-1')
    assert light['complete'] and not light['conflicts']['checked'] and len(light['sample']) == 1
    call(port, full, 'mod/conflicts?name=Higher&limit=-1', status=400)
    call(port, full, 'mod/conflicts?name=Higher&path=../Disabled', status=400)
    call(port, full, 'mod?name=Missing', status=400)
    subset = paths + paths[:1]
    origins = api('vfs/lookup', dict(target, fields=['origins'], paths=subset))
    assert origins['complete'] and origins['files'][0] == origins['files'][-1]
    assert all(set(row) == {'path', 'origins', 'winner', 'status'} for row in origins['files'])
    api('vfs/lookup', dict(target, fields=['winner'], paths=subset), 400)
    for layer, membership, present in [('Higher', {0, 3, 4}, True), ('Disabled', {0, 1, 3, 4}, False)]:
        report = api('analyze/paths', dict(target, paths=subset, name=layer))
        assert report['complete'] and report['count'] == len(subset), report
        assert report['snapshot']['state'] == 'no-observed-divergence'
        assert report['snapshot']['mappingRechecked']
        boundary = report['snapshot']['observations']
        assert boundary['before'] == boundary['after']
        assert len(boundary['before']['pluginOrderSha256']) == 64 and boundary['before']['pluginCount'] > 0
        for i, row in enumerate(report['files']):
            assert row['looseMember'] == (i in membership) and row['status'] == 'ok', row
            assert row['provider'] == (present and i in membership), row
            assert row['origins'] == origins['files'][i]['origins'] and row['winner'] == origins['files'][i]['winner']
    api('analyze/paths', dict(target, name='Higher', paths=['../a']), 400)
    api('analyze/paths', dict(target, name='Higher', paths=subset, expectedProfile='Other'), 400)
    api('analyze/paths', dict(target, name='Higher', paths=paths[:1]*257), 400)
    print('Mod receipts, sampled conflicts, disabled loose files and origin-only VFS checked', flush=True)
    items = api('overwrite')
    assert items['complete'] and not items['atomic']
    assert next(r for r in items['files'] if r['path'] == paths[3]) == dict(
        path=paths[3], bytes=known[3].stat().st_size, modifiedNs=known[3].stat().st_mtime_ns)
    print('Profile settings, mod file pagination, invalid paths and Overwrite verified', flush=True)
    sample_dll = base/'mods/Lower/SKSE/Plugins/NativeSample.dll'
    if sample_dll.exists():
        def dll(name, expected=200):
            return api('runtime/dll?' + urlencode(dict(path=name)), expected=expected)
        good = dll('SKSE/Plugins/NativeSample.dll')
        item, = good['files']
        assert good['complete'] and good['snapshot']['mappingRechecked'] and item['winner'] == 'Lower', good
        assert item['sha256'] == sha256(sample_dll.read_bytes()).hexdigest()
        assert item['pe']['architecture'] == 'x64' and 'qt6core.dll' in map(str.lower, item['pe']['imports'])
        bad = dll('SKSE/Plugins/Broken.dll')
        assert not bad['complete'] and bad['files'][0]['peError'] == 'Truncated PE'
        assert bad['files'][0]['sha256'] == sha256(b'MZ').hexdigest()
        assert dll('SKSE/Plugins/Absent.dll')['files'][0]['status'] == 'not-found'
        for name in ('SKSE/other.dll', 'SKSE/Plugins/../a.dll', '../b.dll', 'SKSE/Plugins/file.txt'):
            dll(name, 400)
        multi = call(port, full, 'mod/conflicts?name=Disabled&path=OriginBatch')
        assert multi['complete'] and multi['files'] == multi['conflicts']['succeeded'] == 519, multi['conflicts']
        print('Static DLLs, same-byte hash and three batches of origins OK', flush=True)
    snapshot = api('snapshot')
    mods = api('mods?fields=active,essential,priority,version')
    assert mods['mods'] == snapshot['mods'] and mods['count'] == len(snapshot['mods'])
    assert api('plugins')['plugins'] == snapshot['plugins']
    names = ['Higher', 'Lower']
    selected = api('mods?' + urlencode(dict(name=names, fields='priority'), doseq=True))
    assert selected['mods'] == [dict(mod=m['mod'], priority=m['priority']) for m in snapshot['mods'] if m['mod'] in names]
    api('plugins?fields=name', expected=400)
    api('mods?name=does-not-exist', expected=400)
    api('plugins?expectedProfile=Old', expected=400)
    diff = api('snapshot/diff', dict(before=snapshot, after=dict(snapshot, plugins=snapshot['plugins'][1:])))
    assert diff['sameInstance'] and diff['mods'] == [] and diff['plugins'] == [
        dict(before=snapshot['plugins'][0], after=None)]
    api('snapshot/diff', {}, 400)
    roots_by_name = {r['plugin'].casefold(): r for r in snapshot['plugins']}
    edges = api('dependencies')['edges']
    assert edges == [dict(plugin=p['plugin'], mod=p['origin'], master=m,
                          masterMod=roots_by_name.get(m.casefold(), {}).get('origin'))
                     for p in snapshot['plugins'] for m in p['masters']]
    if edges:
        name = edges[0]['plugin']
        selected = api('dependencies?' + urlencode(dict(plugin=name.upper(), direction='masters')))
        assert selected['edges'] == [e for e in edges if e['plugin'] == name]
    assert api('diagnostics')['plugins'] == len(roots_by_name)
    assert set(api('dependencies?mod=Lower')['remainingActive']) == {r['plugin'] for r in snapshot['plugins'] if r['active']}
    assert api('vfs?path=BridgeNative&kind=both')['files']
    api('vfs?kind=invalid', expected=400)
    for route in ('origins', 'resolve'):
        arg = route + '?' + urlencode(dict(path=paths[0]))
        api(arg, expected=403)
        answer = call(port, key_path.read_text('ascii'), arg)
        if route == 'resolve':
            assert Path(answer['real']) == known[0]
        else:
            assert answer['origins'][0] == 'Higher'
    print('Selective lists, dependency edges, snapshot diff and VFS providers OK', flush=True)
    batch = paths + [f'BridgeNative/absent-{i}.nif' for i in range(252)]
    for route in ('vfs/lookup', 'vfs/verify'):
        files = api(route, dict(target, paths=batch))['files']
        assert len(files) == 256 and all(row['status'] == 'not-found' for row in files[4:])
        for i, file in known.items():
            assert Path(files[i]['real']) == file
            if route.endswith('verify'):
                assert files[i]['sha256'] == pins[i]['sha256']
        api(route, dict(target, paths=batch+['too-many.nif']), 400)
        api(route, dict(target, paths=paths, expectedProfile='Other'), 400)
    print('Real VFS lookup + verify 256, 257 rejected, stale target rejected', flush=True)
    connection = dict(port=port, token=token, profiles_path=base/'profiles', edition=edition,
                      expected_instance=first['instanceId'], expected_boot_id=first['serverBootId'],
                      expected_profile=profile)

    def run_job(data):
        start = api('research/start', dict(data, **target))
        route = 'research/status?id=' + start['id']

        def read():
            value = api(route + '&select=summary')
            return value if value['terminal'] else None

        ended = wait_for(read)
        assert ended['state'] == 'done', str(ended)[:330]
        result = api(route)
        for key in ('id', 'profile', 'mode', 'instanceId', 'serverBootId', 'activeProfile', 'manifestSha256'):
            assert result[key] == start[key]
        return result

    def native_read(_port, route, body=None, **kwargs):
        assert route.split('?')[0] in ('session', 'ping', 'events', 'snapshot', 'vfs/lookup', 'vfs/verify')
        return api(route, body)

    roots = saved_profiles.layout(base)['paths']
    previous = None
    projection = None
    requests = (('saved', {}), ('project', dict(paths=['Data/'+p for p in paths], view='vfs')),
                ('downloads', {}), ('observe', dict(paths=paths)), ('observe', dict(pins=pins)),
                ('generators', {}), ('compatibility', {}))
    for index, (mode, args) in enumerate(requests):
        if index > 1 and (index - 1) % caps['research']['history'] == 0:
            api('research/status?id=' + previous['id'], expected=400)
            fresh = run_job(dict(mode='saved', profile=profile))
            assert encode(fresh['result']) == encode(previous['result'])
            previous = fresh
        body = dict(mode=mode, profile=profile, **args)
        if previous is not None:
            body['savedId'] = previous['id']
        if mode == 'compatibility':
            actual = research.compatibility(**connection, profile=profile, saved_id=previous['id'])
        else:
            job = run_job(body)
            actual = job['result']
        with patch.object(worker, 'native_read', native_read):
            expected = worker.analyze(instance=str(base), roots=roots, request=body,
                                      previous=previous['result'] if previous else None,
                                      endpoint=dict(token='local-test', port=port))
        if mode == 'observe':
            # The reference is a separate live read. Only the download heartbeat
            # can advance without a new event or a different VFS observation.
            now = expected['events']['downloadActivity']
            previous_tick = actual['events']['downloadActivity']['updatedTickMs']
            assert now['updatedTickMs'] >= previous_tick
            now['updatedTickMs'] = previous_tick
        if encode(expected) != encode(actual):
            def difference(a, b, path=''):
                if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
                    return next(difference(a[k], b[k], path+'/'+k) for k in a if encode(a[k]) != encode(b[k]))
                if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
                    return next(difference(x, y, path+'/'+str(i)) for i, (x, y) in enumerate(zip(a, b))
                                if encode(x) != encode(y))
                return path, str(a)[:120], str(b)[:120]
            raise AssertionError((mode, difference(expected, actual)))
        if mode == 'saved':
            previous = job
        if mode == 'project':
            projection, = actual['profiles']
        if mode == 'observe' and 'paths' in args:
            for i, row in enumerate(actual['files']):
                prediction = projection['selected']['Data/' + paths[i]]
                if i in known:
                    assert Path(row['real']) == Path(prediction['providers'][0]['path']) == known[i]
                    assert row['origins'] == prediction['expectedOrigins']
                else:
                    assert prediction is None and row['status'] == 'not-found'
        if mode == 'observe' and 'pins' in args:
            assert actual['complete'] and actual['verification']
        if mode == 'compatibility':
            assert actual['readComplete'] and not actual['projectionIssues']
            print('Compatibility', sha256(encode(actual)).hexdigest(), flush=True)
        elif mode == 'generators':
            assert actual['readComplete'] and actual['alternativesComplete']
        else:
            assert actual['complete']
        print(mode, 'match', flush=True)

    (base / 'menu.json').write_bytes(encode(dict(pid=pid, action='check')))
    wait_for(lambda: (base / 'ui.json').is_file())
    ui = json.loads((base / 'ui.json').read_bytes())
    assert ui['silent'] and ui['programs'] == 0 and ui['ticks'] > 1
    identifier = re.search('([a-f0-9]{32})$', ui['identity'])
    assert identifier and ui['count'], ui['summary']
    route = 'research/status?id=' + identifier[1]
    gui = api(route)
    assert gui['state'] == 'done' and gui['activeProfile'] == gui['profile'] == profile
    assert gui['serverBootId'] == first['serverBootId'] and gui['instanceId'] == first['instanceId']
    assert encode(gui['result']) == encode(actual)
    row, = actual['profiles']
    rows = row['findings']
    if (base / 'mods/Lower/ParallaxGen_Diff.json').is_file():
        sys.path.insert(0, str(Path(__file__).parent))
        import model_fixture
        assert caps['research']['pgDifferenceFilters'] == ['q']
        model_fixture.check(lambda suffix, status: api(route + suffix, expected=status), 'compatibility', actual)
        for i, model in enumerate(model_fixture.FILES):
            selected = ui['pg'][i]
            assert selected['count'] == 1 and selected['selected'].endswith(model)
            assert model in selected['details'] and 'Disabled' in selected['details']
            assert 'CRC32' in selected['details'] and 'research.' not in selected['details']
    assert len(rows) == ui['rows'] and ui['count'] == f'{len(rows)} / {len(rows)}'
    if rows:
        assert rows[0]['subject'] == ui['subject'] and rows[0]['rule'] == ui['rule']
        advice = actual['recommendations'][ui['rule']]
        if rows[0].get('modelIndices'):
            assert 'CRC32' in ui['details'] and 'Disabled' in ui['details']
        else:
            assert ui['details'].startswith(advice + '\n\n') and json.loads(ui['details'][len(advice):]) == rows[0]
        page = api(route + '&select=/profiles/0/findings&q=' + ui['rule'])
        assert ui['filtered'] == f'{page["total"]} / {len(rows)}'
    if 'worstAt' in ui:
        end = ui['worstAt']
        overlaps = [(path, stop - start) for start, stop, path in observations
                    if start <= end and stop >= end - ui['worstMs']]
        print('Longest timer interval, stage', ui['worstStage'], 'overlapping requests', overlaps[:8], flush=True)
    print('UI', ui['menu'], ui['summary'], 'matching job, rows and detail', ui['ticks'], ui['worstMs'], flush=True)

    if 'profiles' in caps:
        sys.path.insert(0, str(Path(__file__).parent))
        from check_changes import profiles as check_profiles

        def trusted(path, body=None, status=200):
            return call(port, full, path, body, status)

        for operation in ('clone', 'select', 'rename'):
            api('profiles/' + operation, {}, expected=403)
        check_profiles(base, pid, trusted, first, profile)
        if 'modToggleBatchLimit' in caps:
            for operation in ('mods/preview', 'mods/rename', 'mods/priority', 'toggle', 'refresh'):
                api(operation, {}, expected=403)
            from check_changes import mod_actions
            mod_actions(base, trusted, first, profile)
        if caps.get('launchOperationEvidence') and (base/'bridge-probe.exe').exists():
            api('run', {}, expected=403)
            from check_launch import check as check_launch
            check_launch(base, trusted, first, profile)


if __name__ == '__main__':
    run(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), Path(sys.argv[6]))

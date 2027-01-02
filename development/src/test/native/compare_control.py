"""Use the actual native HTTP environment service with an isolated UI adapter."""
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
from secrets import token_hex
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.parse import urlencode

RISK = 'yes-I-read-the-docs-and-accept-irreversible-changes'
FIXTURE = dict(saveStem='Trial', essSha256=sha256(b'test-ess').hexdigest(),
               skseSha256=sha256(b'test-skse').hexdigest())
LOCALE = Path(__file__).resolve().parents[2]/'main/plugin_mo2aibridge/locale'
SOURCE = 'Фикстура исходная'
SUBSET = 'Выбор SE + α'
SELECTION = dict(enabledMods=['Основа', 'Выбрано'], enabledPlugins=['Use.esp', 'Base.esm'],
                 reason='Test the two installed components in the private SE profile.')


@contextmanager
def running(exe, edition, *, observer=None, probe_loader=False):
    token, limited = token_hex(16), token_hex(16)
    with TemporaryDirectory(dir=exe.parent, prefix='env-http-') as sandbox:
        args = [exe, LOCALE, edition]
        if observer:
            args.append('--probe-model' if probe_loader else '--model')
        with subprocess.Popen(args, cwd=sandbox, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as proc:
            ok = False
            try:
                proc.stdin.write(json.dumps(dict(token=token, read=limited, observer=observer)).encode() + b'\n')
                proc.stdin.flush()
                port = int(proc.stdout.readline())

                def api(route, body=None, expected=200, key=token):
                    conn = HTTPConnection('127.0.0.1', port, timeout=20)
                    try:
                        data = None if body is None else json.dumps(body).encode()
                        conn.request('GET' if body is None else 'POST', '/' + route, body=data,
                                     headers={'X-Token': key, 'Content-Type': 'application/json'})
                        reply = conn.getresponse()
                        raw = reply.read()
                        if reply.status == 202 and route.startswith('environment/'):
                            op = json.loads(raw)['operation']
                            assert op['operationId'] == body['operationId'] and op['route'] == '/' + route
                            deadline = monotonic() + 25
                            while not op['terminal'] and monotonic() < deadline:
                                sleep(.05)
                                op = api('operations?' + urlencode(dict(id=op['id'])))
                            assert op['terminal'] and op['httpStatus'] == expected, op['state']
                            return dict(op['result'], operation=op)
                        assert reply.status == expected, (route, reply.status, raw[:250])
                        return json.loads(raw) if expected in (200, 500) else None
                    finally:
                        conn.close()

                for path in ('environment', 'environment/prepare', 'environment/restore',
                             'environment/checkpoint', 'test/authorize', 'test/dispatch'):
                    api(path, None if path == 'environment' else {}, 403, limited)
                first = api('session?include=ping')
                assert first['mo2Pid'] == proc.pid and first['ping']['profile'] == 'Original'
                profiles = Path(first['profilesPath']).resolve(strict=True)
                assert profiles.parent.parent == Path(sandbox).resolve() and profiles.name == 'profiles'
                assert first['capabilities']['environmentSaveFixture'] == 'source-profile-pair/1'
                assert first['capabilities']['environmentSourceOrder'] == 'profile-order/1'
                api('environment?sourceProfile=Original', None, 403, limited)
                api('environment?resources=1', None, 403, limited)
                assert api('environment')['state'] == 'idle'
                yield api, port, token, first, profiles
                ok = True
            finally:
                proc.communicate(b'quit\n', timeout=10)
                if ok:
                    assert proc.returncode == 0


def contents(root):
    return {str(f.relative_to(root)): (f.stat().st_ino, f.stat().st_mtime_ns, sha256(f.read_bytes()).hexdigest())
            for f in root.rglob('*') if f.is_file()}


def body(first, profile='Original', lease=None):
    return dict(operationId=token_hex(16), expectedProfile=profile, expectedInstance=first['instanceId'],
                expectedServerBootId=first['serverBootId'], leaseId=lease or token_hex(16),
                iUnderstandTheRisk=RISK)


def prepared(row, local, state='prepared'):
    assert row['state'] == state and row['ready'] is True and row['recoveryRequired'] is False, row.get('error')
    assert row['sourceProfile'] == SOURCE and row['originalProfile'] == 'Original'
    assert row['evidence']['profile']['saveFixture'] == dict(
        FIXTURE, sourceVerified=True, copyVerified=True, localDirectory=str(local))
    if state == 'prepared':
        assert row['evidence']['profileReady'] and row['evidence']['vfsReady']
        assert row['evidence']['vfs']['mismatches'] == 0
    else:
        assert row['evidence']['profileRestored'] and row['profile'] == 'Original'


def lifecycle(api, first, profiles, edition):
    runtime = 'se' if edition == 'se' else 'vr-hardware'
    before = contents(profiles)
    target = 'Autotest-20261231-190102-c11a0b'
    folder = profiles/target
    local = folder/'saves'
    pins = [dict(path='no/file.txt', absent=True)]
    lookup = 'environment?' + urlencode(dict(sourceProfile=SOURCE,
        expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId'], expectedProfile='Original'))
    source = api(lookup)
    assert source['state'] == 'idle' and source['sourceOrder']['profile'] == SOURCE
    hashes = source['sourceOrder']['orderSha256']
    assert hashes == {name: sha256((profiles/SOURCE/name).read_bytes()).hexdigest()
                      for name in ('modlist.txt', 'plugins.txt', 'loadorder.txt')}
    assert ('SkyrimVR.esm' in source['sourceOrder']['primaryPlugins']) == (edition == 'vr')
    # The shared HTTP parser ignores blank query values, as in 2.7.
    assert 'sourceOrder' not in api('environment?sourceProfile=')
    for name in ('..', '../Original', 'original', 'absent', 'Original&sourceProfile=Original'):
        api('environment?sourceProfile=' + name, expected=400)
    fields = dict(sourceProfile=SOURCE, testProfile=target, runtime=runtime, vfsPins=pins, orderSha256=hashes)
    stale = dict(hashes, **{'plugins.txt': '0'*64})
    refused = api('environment/prepare', dict(body(first), **dict(fields, orderSha256=stale)))
    assert not refused['applied'] and not folder.exists() and contents(profiles) == before
    for invalid in (None, dict(FIXTURE, localDirectory='other'), dict(FIXTURE, saveStem='..'),
                    dict(FIXTURE, skseSha256='0'*64), dict(FIXTURE, saveStem='Sibling')):
        refused = api('environment/prepare', dict(body(first), **fields, saveFixture=invalid))
        assert not refused['applied'] and refused['recoveryRequired'] is False, refused
        assert api('environment')['state'] == 'idle' and not folder.exists() and before == contents(profiles)
    mismatch = dict(body(first), **fields, saveFixture=FIXTURE)
    mismatch['vfsPins'] = [dict(path='no/file.txt', real=str(local/'Trial.ess'), sha256=FIXTURE['essSha256'])]
    refused = api('environment/prepare', mismatch)
    assert not refused['applied'] and refused['evidence']['vfs']['mismatches'] == 1, refused
    assert not folder.exists() and before == contents(profiles)
    for disturb in (None, 'locked', 'extra'):
        prepare = dict(body(first), **fields, saveFixture=FIXTURE)
        lease = prepare['leaseId']
        row = api('environment/prepare', prepare)
        prepared(row, local)
        api('environment?' + urlencode(dict(sourceProfile=SOURCE)), expected=400)
        assert row['operation']['state'] == 'succeeded' and row['operation']['operationId'] == prepare['operationId']
        replay = api('environment/prepare', prepare)
        assert replay['operation']['id'] == row['operation']['id']
        history = api('operations?' + urlencode(dict(id=row['operation']['id'])))
        prepared(history['result'], local)
        assert sorted(f.name for f in local.iterdir()) == ['Trial.ess', 'Trial.skse']
        assert not api('test/authorize', body(first, target))['ready']
        for _ in range(2):
            prepared(api('environment'), local)
            prepared(api('test/authorize', body(first, target, lease)), local)
        active = target
        if disturb == 'locked':
            with (folder/'settings.ini').open('rb'):
                locked = api('environment/restore', body(first, target, lease), 500)
                assert locked['state'] == 'blocked' and locked['recoveryRequired'] and not locked['ready']
            assert (local/'Trial.ess').read_bytes() == b'test-ess'
            assert (local/'Trial.skse').read_bytes() == b'test-skse'
            active = api('environment')['profile']
        if disturb == 'extra':
            extra = local/'new.ess'
            with extra.open('xb') as stream:
                stream.write(b'new')
            restore = body(first, target, lease)
            observed = api('environment')
            attempt = api('test/authorize', body(first, target, lease))
            failed = api('environment/restore', restore, 500)
            for result in [observed, attempt, failed]:
                assert result['state'] == 'blocked' and result['recoveryRequired'] and not result['ready'], result
                assert 'saveFixture' not in result['evidence']['profile']
            assert extra.read_bytes() == b'new' and (local/'Trial.ess').read_bytes() == b'test-ess'
            assert (local/'Trial.skse').read_bytes() == b'test-skse'
            op = failed['operation']
            assert op['state'] == 'failed' and op['terminal'] and op['httpStatus'] == 500
            record = api('operations?' + urlencode(dict(id=op['id'])))
            assert record['result']['leaseId'] == lease and record['result']['recoveryRequired']
            extra.unlink()
            # Resolving the conflict does not re-execute the failed operation.
            replay = api('environment/restore', restore, 500)
            assert replay['operation']['id'] == op['id'] and local.is_dir()
            retained = api('environment')
            assert retained['state'] == 'blocked' and retained['leaseId'] == lease
            active = retained['profile']
        result = api('environment/restore', body(first, active, lease))
        prepared(result, local, 'restored')
        assert result['evidence']['profile'] == row['evidence']['profile']
        prepared(api('environment'), local, 'restored')
        assert api(lookup)['sourceOrder'] == source['sourceOrder']
        assert not folder.exists() and contents(profiles) == before
        expired = api('environment/prepare', dict(prepare, operationId=token_hex(16)))
        assert expired['state'] == 'blocked' and not expired['applied'] and not folder.exists()
    print(edition, 'HTTP isolation, VFS rollback, replay, launch preconditions, late save and recovery OK')


def preferences(api, first, profiles, edition):
    # Only the throwaway model's files are changed. Exercise every INI read
    # by the game, including optional tweaks and the secondary SaveGame keys.
    source, target = 'Isolation', 'Autotest-20261231-190409-1ca1ae'
    donor, folder = profiles/source, profiles/target
    donor.mkdir()
    for name in ('modlist.txt', 'plugins.txt', 'loadorder.txt'):
        (donor/name).write_bytes(b'# fixture\n')
    (donor/'skyrim.ini').write_bytes(b'[General]\nsLocalSavePath=old\\\n')
    (donor/'skyrimcustom.ini').write_bytes(b'[General]\n; local note \xdf\n')
    (donor/'skyrimvr.ini').write_bytes(b'; no override\n')
    (donor/'skyrimprefs.ini').write_bytes(b'\xef\xbb\xbf[SaveGame]\rbSaveOnTravel=1\r')
    tweaks = donor/'initweaks.ini'
    request = dict(sourceProfile=source, testProfile=target, runtime='se' if edition == 'se' else 'vr-hardware')
    for raw in (b'[General]\nsLocalSavePath=elsewhere\\\n', b'[SaveGame]\rbSaveOnWait=1\r'):
        tweaks.write_bytes(raw)
        before = contents(profiles)
        refused = api('environment/prepare', dict(body(first), **request))
        assert not refused['ready'] and not refused['recoveryRequired'] and not folder.exists()
        assert 'initweaks.ini' in refused['error'], refused.get('error')
        assert contents(profiles) == before
    tweaks.write_bytes(b'[Other]\nignored=foo;bar\n')
    before = contents(profiles)
    row = api('environment/prepare', dict(body(first), **request))
    assert row['ready'], row.get('error')
    lease = row['leaseId']
    try:
        assert b'sLocalSavePath=__MO_Saves\\' in (folder/'skyrim.ini').read_bytes()
        assert b'bSaveOnTravel=0' in (folder/'skyrimprefs.ini').read_bytes()
        assert b'\xdf' in (folder/'skyrimcustom.ini').read_bytes()
        cases = [
            ('skyrim.ini', b'; comment\rsLocalSavePath=elsewhere\\\r'),
            ('skyrimprefs.ini', b'[General]\nsLocalSavePath=elsewhere\\\n'),
            ('skyrimcustom.ini', b'[General]\nbUseMyGamesDirectory=0\n'),
            ('skyrimvr.ini', b'[General]\nSLOCALSavePath = elsewhere\\\n'),
            ('initweaks.ini', b'[General] ; override\rsLocalSavePath=elsewhere\\\r'),
            ('initweaks.ini', b'[Main]\rbsaveonrest=1\r'),
            ('initweaks.ini', b'\x00sLocalSavePath=elsewhere\\\n'),
            ('skyrimprefs.ini', b'[SaveGame]\nbSaveOnPause=1\n'),
            ('skyrimprefs.ini', b'[Main]\nbSaveOnWait=1\nbSaveOnWait=0\n'),
            ('skyrimprefs.ini', b'bsaveonrest=false\n'),
        ]
        if edition == 'se':
            cases.append(('skyrimcustom.ini', b'[General]\nbAlwaysActive=0\nbAlwaysActive=1\n'))
        with (folder/'skyrimprefs.ini').open('r+b'):
            assert not api('test/authorize', body(first, target, lease))['ready']
        for name, suffix in cases:
            p = folder/name
            raw = p.read_bytes()
            try:
                p.write_bytes(raw + suffix)
                for result in (api('environment'), api('test/authorize', body(first, target, lease))):
                    assert result['state'] == 'blocked' and result['recoveryRequired'], (name, suffix, result.get('error'))
                    assert not result['ready'] and not result['evidence']['profileReady']
            finally:
                p.write_bytes(raw)
        assert api('test/authorize', body(first, target, lease))['ready']
    finally:
        restored = api('environment/restore', body(first, target, lease))
        assert restored['ready'] and contents(profiles) == before
    print(edition, 'private save paths, legacy comments and autosave overrides,', len(cases), 'late changes refused')


def registration_order(api, first, profiles, edition):
    source, target = 'Priority', 'Autotest-20261231-200501-01beae'
    donor, folder = profiles/source, profiles/target
    donor.mkdir()
    rows = '\ufeff# test\r\n+Выбрано\n-Лишний\r+Основа'.encode()
    (donor/'modlist.txt').write_bytes(rows)
    for name in ('plugins.txt', 'loadorder.txt'):
        (donor/name).write_bytes(b'# test\n')
    runtime = 'se' if edition == 'se' else 'vr-hardware'
    before = contents(profiles)
    observation = profiles.parent/'plugins/simulated-active-mods.txt'
    # The first observation is part of the proof too. Checking that each
    # requested mod exists would miss an extra mod or a swapped priority.
    for reported in ('+Выбрано\n+Лишний\n+Основа', '+Основа\n+Выбрано', '+Основа'):
        observation.write_bytes(reported.encode())
        row = api('environment/prepare', dict(body(first), sourceProfile=source, testProfile=target, runtime=runtime))
        assert not row['ready'] and 'priorities' in row['error'] and not row['recoveryRequired']
        assert contents(profiles) == before
    observation.write_bytes('+Выбрано\n+Основа'.encode())
    row = api('environment/prepare', dict(body(first), sourceProfile=source, testProfile=target, runtime=runtime))
    assert row['ready'], row.get('error')
    try:
        observation.write_bytes('+Основа\n+Выбрано'.encode())
        assert not api('environment')['ready']
        assert not api('test/authorize', body(first, target, row['leaseId']))['ready']
        observation.unlink()
        assert api('environment')['ready']
        p = folder/'modlist.txt'
        assert p.read_bytes() == rows
        for mod in ('-Неактивный', '-Не установлен', '-Лишний', '+Неактивный'):
            added = rows.replace(b'\r\n', b'\r\n' + mod.encode() + b'\r\n')
            p.write_bytes(added)
            # A new inactive, installed registration is harmless during
            # activation. After prepare the order digest is already pinned.
            assert not api('environment')['ready']
            p.write_bytes(rows)
            assert api('environment')['ready']
        p.write_bytes('\ufeff+Основа\n-Лишний\n+Выбрано\n'.encode())
        assert not api('test/authorize', body(first, target, row['leaseId']))['ready']
        p.write_bytes(rows)
    finally:
        result = api('environment/restore', body(first, target, row['leaseId']))
        assert result['ready'] and contents(profiles) == before
    print(edition, 'pinned priority and late mod list changes OK')


def requirements(api, first, profiles, edition):
    before = contents(profiles)
    target = 'Autotest-20270102-012133-c0ffee'
    assert first['capabilities']['environmentRequirements'] == 'profile-requirements/1'
    policy = dict(active=['Skyrim.esm', 'BASE.esm', 'Use.esp'], inactive=['inactive.esl'], lastActive='use.esp')

    def request(**options):
        return api('environment/prepare', dict(body(first), **options, sourceProfile='Priority',
                                               testProfile=target, runtime='se' if edition == 'se' else 'vr-hardware'))

    for names in ([], None, ['../Основа'], ['Основа', 'основа'], ['основа'], ['Лишний'], ['Absent']):
        row = request(requiredMods=names)
        assert not row['applied'] and not row['recoveryRequired'] and contents(profiles) == before
    for order in ({}, None, dict(active=[]), dict(active=['Use.esp', 'Base.esm']),
                  dict(active=['Base.esm'], lastActive='Base.esm'), dict(policy, extra=True),
                  dict(policy, inactive=['Use.esp']), dict(policy, inactive=['Missing.esp']),
                  dict(policy, inactive=None), dict(active=['Inactive.esl']), dict(active=['Base.esm', 'base.esm']),
                  dict(policy, lastActive='Skyrim.esm'), dict(active=['../Use.esp'])):
        row = request(pluginOrder=order)
        assert not row['applied'] and not row['recoveryRequired'] and contents(profiles) == before, order
    mods = ['Основа', 'Выбрано']
    for options in (dict(requiredMods=mods), dict(pluginOrder=policy), dict(requiredMods=mods, pluginOrder=policy)):
        row = request(**options)
        assert row['ready'], row.get('error')
        lease = row['leaseId']
        proof = row['evidence']
        assert proof['requirements'] == dict(**options, verified=True, **proof['observedOrder'])
        assert api('test/authorize', body(first, target, lease))['ready']
        observation = profiles.parent/'plugins/simulated-plugins.json'
        observation.write_text(json.dumps([['Use.esp', True, 0, 0], ['Base.esm', True, 1, 1]]))
        try:
            failed = api('environment')
            assert not failed['ready'] and 'requirements' not in failed['evidence']
            assert not api('test/authorize', body(first, target, lease))['ready']
        finally:
            observation.unlink()
        assert api('environment')['evidence']['requirements'] == proof['requirements']
        assert api('environment/restore', body(first, target, lease))['ready'] and contents(profiles) == before
    print(edition, 'required mods, active subsequence, inactive registration, last active and late drift OK')


def reduction(api, first, profiles, edition):
    before = contents(profiles)
    target = 'Autotest-20261231-190104-01feaf'
    folder = profiles/target
    lookup = api('environment?' + urlencode(dict(sourceProfile=SUBSET)))
    order = lookup['sourceOrder']
    assert order['profile'] == SUBSET
    fields = dict(sourceProfile=SUBSET, testProfile=target, runtime='se' if edition == 'se' else 'vr-hardware',
                  orderSha256=order['orderSha256'], copiedProfileMods=SELECTION)
    flag = first['capabilities'].get('environmentCopiedProfileMods')
    if edition == 'vr':
        assert flag is None
        result = api('environment/prepare', dict(body(first), **fields))
        assert not result['applied'] and not folder.exists() and before == contents(profiles)
        return
    assert flag == 'se-reduction/1'

    def refused(request):
        result = api('environment/prepare', dict(body(first), **request))
        assert not result['applied'] and not result['recoveryRequired'], result
        assert not folder.exists() and before == contents(profiles)

    refused({k: v for k, v in fields.items() if k != 'orderSha256'})
    # These are the mods actually reported by the manager independently of
    # what the requested reduction would write into the copy.
    observation = profiles.parent/'plugins/simulated-active-mods.txt'
    observation.write_bytes('+Выбрано\n+Основа'.encode())
    for invalid in (None, {}, dict(SELECTION, reason=' '), dict(SELECTION, path='other'),
                    dict(SELECTION, enabledMods=['A', 'a']), dict(SELECTION, enabledMods=['../Основа']),
                    dict(SELECTION, enabledMods=['Неактивный']), dict(SELECTION, enabledMods=['основа']),
                    dict(SELECTION, enabledMods=['Группа_separator']), dict(SELECTION, enabledPlugins=[]),
                    dict(SELECTION, enabledPlugins=['Inactive.esl']), dict(SELECTION, enabledPlugins=['Unknown.esp']),
                    # Both final cases pass the source check and fail the independent active-list check.
                    dict(SELECTION, enabledPlugins=['Use.esp']), dict(SELECTION, enabledMods=['Основа'])):
        refused(dict(fields, copiedProfileMods=invalid))
    observation.unlink()

    request = dict(body(first), **fields, saveFixture=FIXTURE)
    result = api('environment/prepare', request)
    assert result['ready'] and result['evidence']['profileReady'], result
    profile = result['evidence']['profile']
    expected = {'modlist.txt': ('\ufeff# header\r\n-Лишний\n+Группа_separator\r\n+Выбрано\n'
                                '*DLC: Dawnguard\r\n; visible comment\r\n-Неактивный\n+Основа').encode(),
                'plugins.txt': b'# test\r\n*Base.esm\r\n*Use.esp\n', 'loadorder.txt': b'Base.esm\r\nUse.esp\n'}
    assert {key: (folder/key).read_bytes() for key in expected} == expected
    assert profile['copiedProfileMods'] == dict(
        enabledMods=['Выбрано', 'Основа'], enabledPlugins=['Base.esm', 'Use.esp'],
        sourceHashes=order['orderSha256'], projectedHashes={k: sha256(v).hexdigest() for k, v in expected.items()})
    assert profile['activationVerified'] and profile['additionalPrimaryPlugins'] == ['skyrim.esm', 'update.esm']
    assert set(profile['additionalPrimaryPlugins']) <= set(order['primaryPlugins'])
    assert api('environment')['evidence']['profile'] == profile
    assert (folder/'saves/Trial.ess').read_bytes() == b'test-ess'
    assert api('test/authorize', body(first, target, request['leaseId']))['ready']
    result = api('environment/restore', body(first, target, request['leaseId']))
    assert result['evidence']['profile'] == profile and result['evidence']['profileRestored']
    assert not folder.exists() and before == contents(profiles)
    # MO2 2.5.2 writes the active order in its own format at startApplication.
    # Projected hashes describe the earlier subset, not that final representation.
    trigger = profiles.parent/'plugins/simulate-plugin-write'
    trigger.touch(exist_ok=False)
    try:
        second = dict(body(first), **fields)
        ready = api('environment/prepare', second)
        assert ready['ready'] and ready['evidence']['profile']['copiedProfileMods'] == profile['copiedProfileMods'], ready
        written = dict(expected)
        written['plugins.txt'] = b'*Base.esm\r\n*Use.esp\r\nInactive.esl\r\n'
        written['loadorder.txt'] = b'Skyrim.esm\r\nUpdate.esm\r\nBase.esm\r\nUse.esp\r\nInactive.esl\r\n'
        assert ready['evidence']['profileOrder'] == {k: sha256(v).hexdigest() for k, v in written.items()}

        def auth():
            return api('test/authorize', body(first, target, second['leaseId']))['ready']

        assert auth()
        for leaf in ('plugins.txt', 'loadorder.txt'):
            path = folder/leaf
            assert path.read_bytes() == written[leaf]
            try:
                path.write_bytes(written[leaf] + b'# changed since prepare\r\n')
                assert not auth() and not api('environment')['ready']
                assert path.read_bytes() == written[leaf] + b'# changed since prepare\r\n'
            finally:
                path.write_bytes(written[leaf])
            assert auth()
        assert api('environment/restore', body(first, target, second['leaseId']))['ready']
        assert not folder.exists() and before == contents(profiles)
    finally:
        trigger.unlink()
    print('SE pinned source, projection, native order, late drift, save pair and restoration OK')


def client_check(api, port, token, first, profiles, edition):
    # This test uses the checkout selected by the caller, never a live installation.
    from skyrim_autotest import bridge_environment, native, transport
    key = profiles.parent/'fixture.key'
    key.write_text(token, encoding='ascii')
    cfg = dict(bridge_port=port, bridge_token=str(key), game_edition=edition)
    if edition == 'vr':
        cfg['vr_hardware'] = True
    prior = contents(profiles)
    manager = native.identity(first['mo2Pid'])
    for pinned in (False, True):
        test = 'Autotest-20261231-190103-' + token_hex(3)
        state = dict(configuration=cfg, owned=[], testProfileName=test, preflight=dict(profile=SOURCE))
        session = SimpleNamespace(state=state, save=lambda: None)
        order = api('environment?' + urlencode(dict(sourceProfile=SOURCE)))['sourceOrder']
        bridge_environment.prepare(session, first, manager, token, original_profile='Original',
                                   order_sha256=order['orderSha256'] if pinned else None,
                                   save_fixture=FIXTURE if pinned else None)
        if pinned:
            prepared(api('environment'), profiles/test/'saves')
        else:
            assert not list((profiles/test/'saves').iterdir())
        bridge_environment.verify(state, token, transport.request, 10)
        bridge_environment.restore(session)
        assert state['environmentLease']['state'] == 'restored' and not (profiles/test).exists()
        assert contents(profiles) == prior
    if edition == 'se':
        from skyrim_autotest import copied_profile
        test = 'Autotest-20261231-190105-' + token_hex(3)
        state = dict(configuration=cfg, owned=[], testProfileName=test, preflight=dict(profile=SUBSET))
        session = SimpleNamespace(state=state, save=lambda: None)
        bridge_environment.prepare(session, first, manager, token, original_profile='Original',
                                   save_fixture=FIXTURE, copied_profile_mods=SELECTION)
        source = {name: (profiles / SUBSET / name).read_bytes()
                  for name in ('modlist.txt', 'plugins.txt', 'loadorder.txt')}
        proof = copied_profile.preview(source, SELECTION)
        assert api('environment')['evidence']['profile']['copiedProfileMods'] == proof
        bridge_environment.verify(state, token, transport.request, 10)
        bridge_environment.restore(session)
        assert state['environmentLease']['state'] == 'restored' and contents(profiles) == prior
        print('Autotest SE public reduction and exact reference projection OK')
    print(edition, 'Autotest normal request and explicit fixture option via public client OK')


if __name__ == '__main__':
    executable = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) > 2:
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
    for edition in ('se', 'vr'):
        with running(executable, edition) as (api, port, token, first, profiles):
            lifecycle(api, first, profiles, edition)
            preferences(api, first, profiles, edition)
            registration_order(api, first, profiles, edition)
            requirements(api, first, profiles, edition)
            reduction(api, first, profiles, edition)
            if len(sys.argv) > 2:
                client_check(api, port, token, first, profiles, edition)

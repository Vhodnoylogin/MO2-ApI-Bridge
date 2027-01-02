"""Offline HTTP coverage for registered resources. Only the fixture adapter starts."""
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_hex
import sys
from types import SimpleNamespace
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import SOURCE, FIXTURE, body, contents, running

SCHEMA = 'mo2-environment-resources/1'
STOCK = 'd079238dae5a1cbfbcba014b644ad550a5c8c088007097a463a94b6ad6f7e184'
HEIGHT = '-01.25000000'
PREFERENCES = (b'\xef\xbb\xbf[Other]\nfCharacterHeightOffset=bad\n[Vr]\r\n'
               b'bOneTimeCalibrationCompleted=1\r\nfCharacterHeightOffset=' + HEIGHT.encode() + b'\r\n')


def digest(content):
    return sha256(content).hexdigest()


def resource(path, name, data, kind='vrCalibration', **params):
    path.write_bytes(data)
    return dict(kind=kind, resourceId=name, source=str(path), sha256=digest(data), **params)


def register(path, *entries):
    raw = json.dumps(dict(schema=SCHEMA, entries=entries), ensure_ascii=False).encode()
    path.write_bytes(raw)
    return raw


def lookup(api, state, *entries):
    query = urlencode(dict(resources=1, sourceProfile=SOURCE))
    row = api('environment?' + query)
    assert row['sourceOrder']['profile'] == SOURCE
    assert row['resources'] == dict(state=state, schema=SCHEMA, entries=[
        {key: value for key, value in entry.items() if key != 'source'}
        for entry in sorted(entries, key=lambda x: x['resourceId'])]), row['resources']


def client(api, first, profiles, token, port, edition, **options):
    from skyrim_autotest import bridge_environment, native, transport
    prior = contents(profiles)
    key = profiles.parent / 'resource-test.key'
    key.write_text(token, encoding='ascii')
    cfg = dict(bridge_port=port, bridge_token=str(key), game_edition=edition)
    if edition == 'vr' and 'vr_calibration' not in options:
        cfg['vr_hardware'] = True
    manager = native.identity(first['mo2Pid'])
    test = 'Autotest-20261231-191210-' + token_hex(3)
    state = dict(configuration=cfg, owned=[], testProfileName=test, preflight=dict(profile=SOURCE))
    session = SimpleNamespace(state=state, save=lambda: None)
    bridge_environment.prepare(session, first, manager, token, original_profile='Original',
                               save_fixture=FIXTURE, **options)
    row = api('environment')
    assert row['profile'] == test and row['state'] == 'prepared' and row['ready']
    bridge_environment.verify(state, token, transport.request, 10)
    bridge_environment.restore(session)
    assert state['environmentLease']['state'] == 'restored'
    assert contents(profiles) == prior and not (profiles/test).exists()
    print(edition, 'public client verified', ', '.join(options))


def registry(api, first, profiles, edition):
    assert first['capabilities']['environmentResources'] == SCHEMA
    root = profiles.parent
    config = root/'runtime/MO2ApIBridge/environment-resources.json'
    assert not config.exists()
    lookup(api, 'absent')
    api('environment?resources=0', expected=400)
    api('environment?resources=1&resources=1', expected=400)
    source = resource(root/'Настройки.ini', 'VR-1', PREFERENCES)
    for raw in (b'', b'null', b'{}', b'\xff', b'{"entries":[],"schema":"mo2-environment-resources/1","entries":[]}',
                b'{"entries":[],"schema":"other"}', b' ' * (262144 + 1)):
        config.write_bytes(raw)
        lookup(api, 'invalid')
    for row in (dict(source, resourceId='..'), dict(source, resourceId='bad.'),
                dict(source, source='relative'), dict(source, source=r'\\host\share\cfg'),
                dict(source, kind='other'), dict(source, sha256='xyz'), dict(source, unknown=0)):
        register(config, row)
        lookup(api, 'invalid')
    register(config, source, dict(source, resourceId='vr-1'))
    lookup(api, 'invalid')
    # An unrelated invalid registry cannot break an ordinary lease.
    prior = contents(profiles)
    target = 'Autotest-20261231-191213-' + token_hex(3)
    request = dict(body(first), testProfile=target, sourceProfile=SOURCE,
                   runtime='se' if edition == 'se' else 'vr-hardware')
    assert api('environment/prepare', request)['ready']
    assert api('environment/restore', body(first, target, request['leaseId']))['ready']
    assert contents(profiles) == prior
    register(config, source)
    lookup(api, 'loaded', source)
    print(edition, 'resource inventory, invalid registries and ordinary lease OK')


def open_composite(api, first, profiles, stock):
    # Four exact spellings, plus a similar but unrelated name. Preserve
    # the BOM, mixed line endings, comments and the missing final newline.
    from skyrim_autotest.steamvr_profile import steamvr_modlist
    names = [b'OpenComposite Unleashed for Skyrim VR',
             b'Open Composite Unleashed for Skyrim VR',
             b'OpenComposite Unleashed for Skyrim VR - No Grip Ready Weapon',
             b'OPEN COMPOSITE UNLEASHED FOR SKYRIM VR - NO GRIP READY WEAPON']
    data = (b'\xef\xbb\xbf+' + names[0] + b'\r# keep\r+' + names[1] + b'\r\n+Other\n+' +
            names[2] + b'\r-' + names[3] + b'\n+' + names[0] + b' Extra')
    raw = stock.read_bytes()
    assert digest(raw) == STOCK
    (profiles.parent/'game/openvr_api.dll').write_bytes(raw)
    source = profiles/SOURCE/'modlist.txt'
    target = 'Autotest-20261231-191316-' + token_hex(3)
    for runtime in ('vr-hardware', 'vr-virtual'):
        for original in (data, data.replace(b'-' + names[3], b'+' + names[3])):
            source.write_bytes(original)
            prior = contents(profiles)
            request = dict(body(first), sourceProfile=SOURCE, runtime=runtime, testProfile=target)
            row = api('environment/prepare', request)
            assert row['ready'], row.get('error')
            try:
                actual = (profiles/target/'modlist.txt').read_bytes()
                if runtime == 'vr-hardware':
                    assert actual == original
                else:
                    projected = steamvr_modlist(original.decode('utf-8-sig')).splitlines()
                    assert actual.decode('utf-8-sig').splitlines() == projected
                    assert len(actual) == len(original)
                    assert all(a == b or (a == ord('-') and b == ord('+')) for a, b in zip(actual, original))
                assert api('test/authorize', body(first, target, row['leaseId']))['ready']
            finally:
                result = api('environment/restore', body(first, target, row['leaseId']))
                assert result['ready'] and not (profiles/target).exists() and contents(profiles) == prior
    print('VR mixed order bytes, exact OCU matching and unchanged hardware profiles OK')


def wands(api, first, profiles, edition, stock):
    name = 'activationHandStartupFixture'
    capability = first['capabilities'].get('environmentActivationHand')
    assert capability == ('virtual-vr-wands/1' if edition == 'vr' else None)
    target = 'Autotest-20261231-191300-' + token_hex(3)
    folder = profiles/target
    donor = profiles/SOURCE

    def request(mode, flag):
        return dict(body(first), runtime=mode, sourceProfile=SOURCE, testProfile=target, **{name: flag})

    def refused(mode, flag):
        prior = contents(profiles)
        row = api('environment/prepare', request(mode, flag))
        assert not row['ready'] and not row['recoveryRequired'] and not row['applied']
        assert not folder.exists() and contents(profiles) == prior
        return row['error']

    assert 'activation-hand' in refused('se' if edition == 'se' else 'vr-hardware', True)
    if edition == 'se':
        return
    for bad in (False, None, 1, 'true', [], {'value': 1}):
        assert 'activation-hand' in refused('vr-virtual', bad)
    for leaf, invalid in [('skyrimvr.ini', b'[VRInput]\nbActivateWithBothWands=0'),
                          ('initweaks.ini', b'[VRInput]\nbActivateWithBothWands=1;0'),
                          ('skyrim.ini', b'[VRInput]\n[vrinput]'),
                          ('skyrimprefs.ini', b'[VRInput]\nbActivateWithBothWands=0\nbActivateWithBothWands=1')]:
        (donor/leaf).write_bytes(invalid)
        assert 'stock openvr_api' not in refused('vr-virtual', True)
        (donor/leaf).unlink()
    if not stock:
        return
    game = profiles.parent/'game/openvr_api.dll'
    raw = stock.read_bytes()
    assert digest(raw) == STOCK
    game.write_bytes(raw)
    config = profiles.parent/'runtime/MO2ApIBridge/environment-resources.json'
    calibration = resource(profiles.parent/'height.ini', 'fixture', PREFERENCES)
    register(config, calibration)
    source = donor/'skyrimprefs.ini'
    prior = b'\xef\xbb\xbf[VRInput]\r\nbActivateWithBothWands=0\r\nOther=keep\r\n'
    source.write_bytes(prior)
    before = contents(profiles)
    prepare = dict(request('vr-virtual', True), saveFixture=FIXTURE, screenshots={'mode': 'native'},
                   vrCalibration=dict(resourceId='fixture', sourceSha256=calibration['sha256']))
    lease = prepare['leaseId']
    result = api('environment/prepare', prepare)
    assert result['ready'], result.get('error')
    config_row = result['evidence']['profile']
    rows = []
    for leaf, original in [('skyrim.ini', None), ('skyrimprefs.ini', prior)]:
        raw = (folder/leaf).read_bytes()
        assert raw.lower().count(b'bactivatewithbothwands=1') == 1
        rows.append(dict(name=leaf, sourcePresent=original is not None,
                         sourceSha256=digest(original or b''), preparedSha256=digest(raw)))
    receipt = dict(setting='bActivateWithBothWands:VRInput', value=True, preferencesVerified=True,
                   sourceVerified=True, files=rows)
    assert config_row[name] == receipt and rows[-1]['preparedSha256'] == config_row['vrCalibration']['preparedSha256']
    assert b'Other=keep' in (folder/'skyrimprefs.ini').read_bytes()
    for path in (source, folder/'skyrim.ini', folder/'skyrimprefs.ini'):
        raw = path.read_bytes()
        if path == source:
            original_file = path.rename(profiles.parent/'held.ini')
            path.write_bytes(raw + b'; changed donor\n')
        else:
            path.write_bytes(raw.replace(b'bActivateWithBothWands=1', b'bActivateWithBothWands=0'))
        for row in (api('environment'), api('test/authorize', body(first, target, lease))):
            assert not row['ready'] and name not in row['evidence']['profile']
        if path == source:
            original_file.replace(path)
        else:
            path.write_bytes(raw)
        assert api('test/authorize', body(first, target, lease))['ready']
    assert source.read_bytes() == prior
    assert api('test/dispatch', body(first, target, lease))['ready']
    private = folder/'skyrim.ini'
    raw = private.read_bytes()
    private.write_bytes(raw + b'\nbActivateWithBothWands=0\n')
    blocked = api('environment/restore', body(first, target, lease), 500)
    assert blocked['recoveryRequired'] and not blocked['ready'] and private.exists()
    private.write_bytes(raw)
    reply = api('environment/restore', body(first, blocked['profile'], lease))
    assert reply['ready'] and reply['evidence']['profile'][name] == receipt
    assert not folder.exists() and before == contents(profiles)
    print(edition, 'virtual-only activation fixture, combined INIs, source and retry OK')


def calibration(api, first, profiles, edition, stock, port, token, *, with_client=False):
    enabled = first['capabilities'].get('environmentVrCalibration')
    assert enabled == ('registered-preferences/1' if edition == 'vr' else None)
    config = profiles.parent/'runtime/MO2ApIBridge/environment-resources.json'
    source = profiles.parent/'Настройки.ini'
    entry = resource(source, 'VR-1', PREFERENCES)
    spec = dict(resourceId='VR-1', sourceSha256=entry['sha256'])
    valid = register(config, entry)
    prior = contents(profiles)
    target = 'Autotest-20261231-191215-' + token_hex(3)
    folder = profiles/target
    request = dict(testProfile=target, sourceProfile=SOURCE, vrCalibration=spec)

    def refuse(runtime='vr-virtual', **fields):
        submitted = dict(request, runtime=runtime)
        submitted.update(fields)
        reply = api('environment/prepare', dict(body(first), **submitted))
        assert not reply['applied'] and not reply['ready'] and not reply['recoveryRequired'], reply
        assert not folder.exists() and contents(profiles) == prior
        return reply['error']

    refuse('vr-hardware' if edition == 'vr' else 'se')
    if edition == 'se':
        refuse()
        return
    for bad in (None, [], dict(spec, heightOffset=HEIGHT), dict(spec, source=str(source)), {},
                dict(spec, resourceId='../file'), dict(spec, sourceSha256='0'*64), dict(spec, resourceId='vr-1')):
        refuse(vrCalibration=bad)
    for data in (b'', b'\xff', PREFERENCES + b'[VR]\n', PREFERENCES + b'fCharacterHeightOffset=2',
                 PREFERENCES.replace(b'=1\r', b'=0\r'), PREFERENCES.replace(HEIGHT.encode(), b'0e2'),
                 PREFERENCES.replace(HEIGHT.encode(), b'1234'), PREFERENCES + b'\0',
                 PREFERENCES + b'[VR', b'x' * (1048576 + 1)):
        bad = resource(source, 'VR-1', data)
        register(config, bad)
        refuse(vrCalibration=dict(spec, sourceSha256=bad['sha256']))
    config.write_bytes(valid)
    refuse()
    source.write_bytes(PREFERENCES)
    donor = profiles/SOURCE/'skyrimprefs.ini'
    donor.write_bytes(b'[VR]\nfCharacterHeightOffset=0\n')
    prior = contents(profiles)
    assert 'already contains' in refuse()
    donor.unlink()
    prior = contents(profiles)
    assert 'stock openvr_api.dll' in refuse()
    if not stock:
        print('vr calibration negative cases OK. Supply the verified stock OpenVR file for positive virtual HTTP.')
        return
    openvr = stock.read_bytes()
    assert digest(openvr) == STOCK
    # Never load this file. Only the virtual root audit in the disposable fixture reads it.
    game = profiles.parent/'game/openvr_api.dll'
    assert game.read_bytes() == b'test-hardware'
    game.write_bytes(openvr)
    for original in (None, b'[VR]\nOther=kept\n[Main]\nbSaveOnWait=1\n'):
        if original is not None:
            donor.write_bytes(original)
        prior = contents(profiles)
        prepare = dict(body(first), **request, runtime='vr-virtual', saveFixture=FIXTURE)
        lease = prepare['leaseId']
        row = api('environment/prepare', prepare)
        assert row['ready'], row.get('error')
        prefs = folder/'skyrimprefs.ini'
        raw = prefs.read_bytes()
        assert b'bOneTimeCalibrationCompleted=1' in raw and HEIGHT.encode() in raw
        if original:
            assert b'Other=kept' in raw
        expected = dict(spec, heightOffset=HEIGHT, sourceVerified=True, preferencesVerified=True,
                        beforePresent=bool(original), beforeSha256=digest(original or b''), preparedSha256=digest(raw))
        assert row['evidence']['profile']['vrCalibration'] == expected
        for item, saved in ((prefs, raw), (config, valid)):
            item.write_bytes(b'[VR]\n')
            for rejected in (api('environment'), api('test/authorize', body(first, target, lease))):
                assert not rejected['ready'] and 'vrCalibration' not in rejected['evidence']['profile']
            item.write_bytes(saved)
            assert api('test/authorize', body(first, target, lease))['ready']
        original_source = source.rename(source.with_suffix('.original'))
        source.write_bytes(PREFERENCES)  # identical content, different file identity
        assert not api('test/authorize', body(first, target, lease))['ready']
        blocked = api('environment/restore', body(first, target, lease), 500)
        assert blocked['recoveryRequired'] and prefs.read_bytes() == raw
        assert 'vrCalibration' not in blocked['evidence']['profile']
        original_source.replace(source)
        assert api('environment/restore', body(first, target, lease))['evidence']['profile']['vrCalibration'] == expected
        assert not folder.exists() and contents(profiles) == prior
    if with_client:
        client(api, first, profiles, token, port, edition, vr_calibration=spec)
    game.write_bytes(b'test-hardware')
    print('vr virtual calibration, stock OpenVR, missing and existing prefs, stale copy and registry OK')


def plugin(root, stem):
    # Deliberately inert bytes. No DLL from the registry is ever loaded.
    return resource(root/(stem + '.bin'), 'plugin-' + stem, b'inert:' + stem.encode(),
                    'stagedPlugin', destination='SKSE/Plugins/' + stem + '.dll')


def pin(entry):
    return {key: entry[key] for key in ('resourceId', 'destination', 'sha256')}


def devbench(api, first, profiles, edition):
    assert first['capabilities']['environmentDevBenchConfig'] == 'registered-json/1'
    root = profiles.parent
    registry = root/'runtime/MO2ApIBridge/environment-resources.json'
    retained = registry.with_name('devbench-config.original')
    destination = 'SKSE/Plugins/devbench/config.json'
    overwrite = root/'overwrite'
    output = overwrite/destination
    original = b'{"port":8921, "alwaysActive":false, "extra":{"flag":true}}'
    prepared = b'{"alwaysActive":true,"extra":{"flag":true},"port":8921}'
    entry = resource(root/'settings.json', 'settings', prepared, 'stagedPlugin', destination=destination)
    prior = dict(entry, beforeSha256=digest(original))
    dll = plugin(root, 'Companion')
    target = 'Autotest-20270101-200000-' + token_hex(3)
    previous = contents(profiles)

    def start(*entries):
        register(registry, *entries)
        request = dict(body(first), testProfile=target, sourceProfile=SOURCE,
                       runtime='se' if edition == 'se' else 'vr-hardware',
                       stagedPlugins=[pin(row) for row in entries])
        return api('environment/prepare', request)

    def refuse(item):
        state = contents(overwrite)
        result = start(item)
        assert not result['ready'] and not result['recoveryRequired'] and not result['applied'], result
        assert contents(overwrite) == state and contents(profiles) == previous

    def prepare(config):
        result = start(config, dll)
        assert result['state'] == 'prepared' and result['ready'], result.get('error')
        assert output.read_bytes() == prepared and (overwrite/dll['destination']).exists()
        row = result['evidence']['stagedPlugins'][0]
        assert row.get('beforeSha256') == config.get('beforeSha256') and row['vfsVerified']
        assert api('test/authorize', body(first, target, result['leaseId']))['ready']
        return result['leaseId']

    def restore(lease, config, state):
        result = api('environment/restore', body(first, target, lease))
        assert result['state'] == 'restored' and result['ready'], result.get('error')
        row = result['evidence']['stagedPlugins'][0]
        assert row['removed'] and row['vfsRestored'] and row.get('beforeSha256') == config.get('beforeSha256')
        assert not retained.exists() and contents(overwrite) == state and contents(profiles) == previous

    for invalid in (dict(dll, beforeSha256=digest(original)), dict(prior, beforeSha256=None),
                    dict(prior, beforeSha256='0'), dict(entry, destination=destination.upper()),
                    dict(entry, destination='SKSE/Plugins/devbench/other.json'),
                    dict(entry, destination='SKSE/Plugins/other/config.json')):
        register(registry, invalid)
        lookup(api, 'invalid')
    for raw in (b'null', b'{}', b'{"alwaysActive":1}', b'{"alwaysActive":true,"alwaysActive":true}',
                b'{"alwaysActive":true,"x":"\xff"}', b'{"alwaysActive":true}' + b' ' * (1 << 20)):
        refuse(resource(root/'invalid.json', 'bad', raw, 'stagedPlugin', destination=destination))
    retained.write_bytes(b'unresolved')
    refuse(entry)
    assert retained.read_bytes() == b'unresolved'
    retained.unlink()
    refuse(prior)
    state = contents(overwrite)
    restore(prepare(entry), entry, state)
    assert not (overwrite/'SKSE').exists()

    output.parent.mkdir(parents=True)
    output.write_bytes(original)
    state = contents(overwrite)
    refuse(entry)
    refuse(dict(prior, beforeSha256='0'*64))
    refuse(resource(root/'modified.json', 'modified', b'{"alwaysActive":true,"port":1}',
                    'stagedPlugin', destination=destination, beforeSha256=digest(original)))
    register(registry, prior)
    lookup(api, 'loaded', prior)
    lease = prepare(prior)
    assert retained.stat().st_ino == state[str(Path(destination))][0]
    saved = output.rename(root/'staged.json')
    output.write_bytes(prepared)  # different object, identical bytes
    assert not api('test/authorize', body(first, target, lease))['ready']
    blocked = api('environment/restore', body(first, target, lease), 500)
    assert blocked['recoveryRequired'] and retained.exists() and output.read_bytes() == prepared
    assert (overwrite/dll['destination']).exists()
    output.unlink()
    saved.rename(output)
    restore(lease, prior, state)
    print(edition, 'DevBench JSON registration, guarded exchange, refusals and exact recovery OK')


def staging(api, first, profiles, edition, stock, port, token):
    assert first['capabilities']['environmentStagedPlugins'] == 'registered-overwrite/1'
    root = profiles.parent
    overwrite = root/'overwrite'
    active = overwrite/'SKSE/Plugins'
    lower = root/'mods/Основа/SKSE/Plugins'
    lower.mkdir(parents=True)
    prior = lower/'First.dll'
    prior.write_bytes(b'original')
    config = root/'runtime/MO2ApIBridge/environment-resources.json'
    one, two = plugin(root, 'First'), plugin(root, 'Second')
    rows = [pin(one), pin(two)]
    low, high = overwrite/one['destination'], overwrite/two['destination']
    valid = register(config, one, two)
    lookup(api, 'loaded', one, two)
    before = contents(profiles)
    target = 'Autotest-20261231-192101-' + token_hex(3)
    folder = profiles/target
    runtime = 'se' if edition == 'se' else 'vr-hardware'
    defaults = dict(testProfile=target, sourceProfile=SOURCE, runtime=runtime, stagedPlugins=rows)

    def refuse(**fields):
        request = dict(defaults)
        request.update(fields)
        state = contents(overwrite)
        result = api('environment/prepare', dict(body(first), **request))
        assert not result['ready'] and not result['recoveryRequired'] and not result['applied'], result
        assert 'stagedPlugins' not in result['evidence']
        assert contents(overwrite) == state and contents(profiles) == before and not folder.exists()
        return result['error']

    for invalid in (None, {}, [], [None], rows * 129, [pin(one), pin(one)], [dict(pin(one), sha256='x')],
                    [dict(pin(one), sha256='0'*64)], [dict(pin(one), resourceId='unknown')],
                    [dict(pin(one), source=one['source'])], [dict(pin(one), destination=two['destination'])],
                    [pin(one), dict(pin(two), destination='SKSE/Plugins/FIRST.dll')]):
        refuse(stagedPlugins=invalid)
    for name in ('Root/File.dll', 'SKSE/Plugins/../bad.dll', 'SKSE/Plugins/a/b.dll', 'SKSE/Plugins/example.ini',
                 'SKSE/Plugins/nul.dll', 'SKSE/Plugins/C:injected.dll', 'SKSE/Plugins/.dll',
                 r'SKSE\Plugins\Bad.dll', '//network/share/file.dll', 'SKSE/Plugins/hidden.DLL '):
        refuse(stagedPlugins=[dict(pin(one), destination=name)])
        register(config, dict(one, destination=name))
        lookup(api, 'invalid')
        config.write_bytes(valid)
    refuse(vfsPins=[dict(path=one['destination'], absent=True)])
    refuse(vfsPins=[dict(path=one['destination'], real=str(prior), sha256=one['sha256'])])
    refuse(vfsPins=[dict(path='assets/test%d' % i, absent=True) for i in range(255)])
    if edition == 'vr':
        forbidden = plugin(root, 'OpenCompositeInput')
        register(config, forbidden)
        assert 'exclusion' in refuse(stagedPlugins=[pin(forbidden)], runtime='vr-virtual')
    for name in ('Unknown', 'Contradiction', 'Hidden'):
        invalid = plugin(root, name)
        register(config, one, invalid)
        error = refuse(stagedPlugins=[pin(one), pin(invalid)])
        assert 'VFS' in error and not (overwrite/'SKSE').exists(), error
    config.write_bytes(valid)
    too_big = resource(root/'large.bin', 'large', b'x' * 1024, 'stagedPlugin', destination='SKSE/Plugins/large.dll')
    register(config, one, too_big)
    assert 'byte budget' in refuse(stagedPlugins=[pin(too_big), pin(one)])
    config.write_bytes(valid)
    # A hard link in the registry and either an occupied first or second
    # destination are all refused without a partial set or a profile change.
    alias = root/'alias.tmp'
    alias.hardlink_to(Path(two['source']))
    refuse()
    alias.unlink()
    assert not (overwrite/'SKSE').exists()
    matching = dict(path=one['destination'], real=str(low), sha256=one['sha256'])

    def prepare():
        request = dict(body(first), **defaults, saveFixture=FIXTURE, vfsPins=[matching])
        result = api('environment/prepare', request)
        assert result['ready'] and result['state'] == 'prepared', result.get('error')
        evidence = result['evidence']
        assert evidence['vfs'] == dict(checked=2, mismatches=0, items=evidence['vfs']['items'])
        assert evidence['stagedPlugins'] == [dict(p, copyVerified=True, sourceVerified=True, vfsVerified=True)
                                             for p in rows]
        assert [item['origins'] for item in evidence['vfs']['items']] == [['Overwrite', 'Основа'], ['Overwrite']]
        for member in (one, two):
            copy = overwrite/member['destination']
            assert copy.read_bytes() == Path(member['source']).read_bytes()
            assert copy.stat().st_ino != Path(member['source']).stat().st_ino
        assert api('test/authorize', body(first, target, request['leaseId']))['ready']
        return request['leaseId']

    def restore(lease, profile=target):
        result = api('environment/restore', body(first, profile, lease))
        assert result['ready'] and result['state'] == 'restored', result.get('error')
        assert result['evidence']['stagedPlugins'] == [dict(p, removed=True, vfsRestored=True) for p in rows]
        assert not low.exists() and not high.exists() and contents(profiles) == before
        assert prior.read_bytes() == b'original'

    def blocked(lease, profile=target):
        result = api('environment/restore', body(first, profile, lease), 500)
        assert result['recoveryRequired'] and not result['ready'] and folder.is_dir()
        assert 'stagedPlugins' not in result['evidence']
        return result

    lease = prepare()
    original = high.rename(root/'retained.bin')
    high.write_bytes(original.read_bytes())  # same name and digest, different object
    assert not api('environment')['ready']
    assert not api('test/authorize', body(first, target, lease))['ready']
    blocked(lease)
    assert low.exists() and high.read_bytes() == original.read_bytes()
    original.replace(high)
    with high.open('rb'):
        blocked(lease)
        assert low.exists() and high.exists()
    restore(lease)
    assert not (overwrite/'SKSE').exists()

    lease = prepare()
    prior.write_bytes(b'drift')
    result = blocked(lease)
    assert result['profile'] == 'Original' and 'providers' in result['error']
    assert not (overwrite/'SKSE').exists()
    prior.write_bytes(b'original')
    restore(lease, 'Original')

    lease = prepare()
    newcomer = active/'unrelated.ini'
    newcomer.write_bytes(b'external')
    blocked(lease)
    assert newcomer.read_bytes() == b'external' and not low.exists() and not high.exists()
    high.write_bytes(b'replacement')
    blocked(lease)
    assert high.read_bytes() == b'replacement'
    high.unlink()
    newcomer.unlink()
    restore(lease)
    assert not (overwrite/'SKSE').exists()

    active.mkdir(parents=True)
    peer = active/'other.dat'
    peer.write_bytes(b'untouched')
    for collision in (high, low):
        collision.write_bytes(b'occupied')
        refuse()
        assert collision.read_bytes() == b'occupied'
        collision.unlink()
    base_overwrite = contents(overwrite)
    lease = prepare()
    old = Path(one['source']).rename(root/'moved.bin')
    Path(one['source']).write_bytes(old.read_bytes())
    assert not api('test/authorize', body(first, target, lease))['ready']
    old.replace(one['source'])
    assert api('environment')['ready']
    restore(lease)
    if len(sys.argv) > 2:
        client(api, first, profiles, token, port, edition, staged_plugins=rows)
        if edition == 'vr' and stock:
            entry = resource(root/'Настройки.ini', 'VR-1', PREFERENCES)
            register(config, one, two, entry)
            raw = stock.read_bytes()
            assert digest(raw) == STOCK
            (root/'game/openvr_api.dll').write_bytes(raw)
            client(api, first, profiles, token, port, edition, staged_plugins=rows,
                   vr_calibration=dict(resourceId='VR-1', sourceSha256=entry['sha256']))
    assert contents(overwrite) == base_overwrite and contents(profiles) == before
    print(edition, 'staging, verified provider return, refusals, rollback and retry OK')


if __name__ == '__main__':
    executable = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) > 2:
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
    stock = Path(sys.argv[3]).resolve(strict=True) if len(sys.argv) > 3 else None
    for edition in ('se', 'vr'):
        with running(executable, edition) as (api, port, token, first, profiles):
            registry(api, first, profiles, edition)
            calibration(api, first, profiles, edition, stock, port, token, with_client=len(sys.argv) > 2)
            staging(api, first, profiles, edition, stock, port, token)
        with running(executable, edition) as (api, _, _, first, profiles):
            devbench(api, first, profiles, edition)
        with running(executable, edition) as (api, _, _, first, profiles):
            wands(api, first, profiles, edition, stock)
    if stock:
        with running(executable, 'vr') as (api, _, _, first, profiles):
            open_composite(api, first, profiles, stock)

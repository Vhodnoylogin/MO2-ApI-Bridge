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
    config = root/'data/environment-resources.json'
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


def calibration(api, first, profiles, edition, stock, port, token):
    enabled = first['capabilities'].get('environmentVrCalibration')
    assert enabled == ('registered-preferences/1' if edition == 'vr' else None)
    config = profiles.parent/'data/environment-resources.json'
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
    if len(sys.argv) > 2:
        client(api, first, profiles, token, port, edition, vr_calibration=spec)
    game.write_bytes(b'test-hardware')
    print('vr virtual calibration, stock OpenVR, missing and existing prefs, stale copy and registry OK')


if __name__ == '__main__':
    executable = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) > 2:
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
    stock = Path(sys.argv[3]).resolve(strict=True) if len(sys.argv) > 3 else None
    for edition in ('se', 'vr'):
        with running(executable, edition) as (api, port, token, first, profiles):
            registry(api, first, profiles, edition)
            calibration(api, first, profiles, edition, stock, port, token)

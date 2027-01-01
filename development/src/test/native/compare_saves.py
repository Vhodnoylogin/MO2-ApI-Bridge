"""HTTP save tests with inert files. The adapter simulates dispatch and idle state."""
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
import sys
from types import SimpleNamespace
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import SOURCE, FIXTURE, body, contents, running
from compare_resources import STOCK

DEV = b'inert test DevBench'
CONFIG = dict(mode='devbench-files', devbenchSha256=sha256(DEV).hexdigest())


def owned(row):
    return row['evidence']['profile']['ownedSaves']


def incomplete(data, operation):
    assert data['launchOperationId'] == operation
    assert data['complete'] is False and data['probeVerified'] is False
    assert data['reason'] == 'incompleteSaveObservation' and data['candidates'] == []


def attempt(run):
    return 'Autotest_' + run.replace('-', '_') + '_checkpoint'


def pair(saves, stem):
    ess = b'TESV_SAVEGAME' + stem.encode()
    skse = b'SKSE' + stem.encode()
    for ext, data in (('ess', ess), ('skse', skse)):
        (saves/(stem + '.' + ext)).write_bytes(data)
    return dict(saveStem=stem, essSha256=sha256(ess).hexdigest(), skseSha256=sha256(skse).hexdigest(),
                essBytes=len(ess), skseBytes=len(skse))


def changed(first, profile, lease, **fields):
    return dict(body(first, profile, lease), **fields)


def query(lease, op):
    return 'environment?' + urlencode(dict(saves=lease, launchOperationId=op))


def prepare(first, runtime):
    target = 'Autotest-20261231-192412-' + token_hex(3)
    return dict(body(first), testProfile=target, sourceProfile=SOURCE, runtime=runtime, ownedSaves=CONFIG)


def provider(profiles):
    path = profiles.parent/'mods/Основа/SKSE/Plugins/devbench.dll'
    path.parent.mkdir(parents=True)
    path.write_bytes(DEV)
    return path


def denied(api, first, profiles, edition):
    before = contents(profiles)
    runtime = 'se' if edition == 'se' else 'vr-hardware'

    def refuse(**extra):
        request = prepare(first, runtime)
        request.update(extra)
        result = api('environment/prepare', request)
        assert not result['ready'] and not result['applied'] and not result['recoveryRequired'], result
        assert contents(profiles) == before and not (profiles/request['testProfile']).exists()

    refuse()  # no DevBench provider
    path = provider(profiles)
    for value in (None, [], {}, dict(CONFIG, path=str(path)), dict(CONFIG, mode='other'),
                  dict(CONFIG, devbenchSha256='0'*64), dict(CONFIG, devbenchSha256='bad')):
        refuse(ownedSaves=value)
    refuse(saveFixture=FIXTURE)
    refuse(vfsPins=[dict(path='SKSE/Plugins/DevBench.DLL', absent=True)])
    refuse(vfsPins=[dict(path='SKSE/Plugins/devbench.dll', real=str(path), sha256='0'*64)])
    refuse(vfsPins=[dict(path='inputs/%d' % index, absent=True) for index in range(256)])
    print(edition, 'owned save opt-in, VFS pins and exclusions OK')


def handoff(directory, saves, operation, pairs):
    """Stand in for a client copying only its confirmed, correlated files."""
    if not pairs:
        return {}
    directory.mkdir(parents=True, exist_ok=False)
    for pair in pairs:
        for ext in ('ess', 'skse'):
            name = pair['saveStem'] + '.' + ext
            target = directory/name
            target.write_bytes((saves/name).read_bytes())
            assert target.stat().st_size == pair[ext + 'Bytes']
            assert sha256(target.read_bytes()).hexdigest() == pair[ext + 'Sha256']
    return dict(saveReceipt=dict(checkpointLaunchOperationId=operation, pairs=pairs))


def exercise(api, first, profiles, runtime, count):
    assert first['capabilities']['environmentOwnedSaves'] == 'client-save-pairs/2'
    before = contents(profiles)
    request = prepare(first, runtime)
    lease, target = request['leaseId'], request['testProfile']
    run = target[9:]
    saves = profiles/target/'saves'
    row = api('environment/prepare', request)
    assert row['ready'] and row['state'] == 'prepared', row.get('error')
    initial = owned(row)
    assert initial['pairs'] == [] and initial['checkpointLaunchOperationId'] is None
    assert initial['launchOperationId'] is None and initial['probeVerified'] and Path(initial['localDirectory']) == saves
    assert owned(api('environment')) == initial
    mapping = initial['mapping']
    probe = saves/('Autotest_Map_' + mapping['marker'] + '.probe')
    assert list(saves.iterdir()) == [probe] and probe.read_bytes() == mapping['nonce'].encode('ascii')
    assert mapping['sha256'] == sha256(probe.read_bytes()).hexdigest() and mapping['preparedBeforeLaunch']

    def dispatch(caller=run):
        call = changed(first, target, lease, callerRunId=caller)
        return api('test/dispatch', call), call['operationId']

    def confirm(op, data):
        return api('environment/checkpoint', changed(first, target, lease, launchOperationId=op, pairs=data))

    def snapshot(op):
        return owned(api(query(lease, op)))

    def refuse_restore():
        refusal = api('environment/restore', body(first, target, lease))
        assert not refusal['ready'] and not refusal['applied'] and saves.is_dir()

    assert not dispatch('foreign')[0]['ready']
    assert not confirm('not-dispatched', [])['applied']
    launched, first_op = dispatch()
    assert launched['ready'], launched
    assert not dispatch()[0]['ready']
    refuse_restore()
    assert api('environment')['state'] == 'awaitingCheckpoint'
    api(query(token_hex(16), first_op), expected=400)
    api(query(lease, token_hex(16)), expected=400)
    api(query(lease, first_op) + '&saves=' + lease, expected=400)
    assert snapshot(first_op)['candidates'] == [] and snapshot(first_op)['complete']
    busy = profiles.parent/'game/simulated-running'
    busy.write_bytes(b'yes')
    live = api(query(lease, first_op))
    assert live['state'] == 'running' and not live['ready'] and owned(live)['complete']
    assert not confirm(first_op, [])['applied']
    pairs = []
    stem = attempt(run)
    if count:
        ess = saves/(stem + '.ess')
        skse = saves/(stem + '.skse')
        ess.write_bytes(b'partial')
        incomplete(snapshot(first_op), first_op)
        skse.write_bytes(b'SKSE')
        incomplete(snapshot(first_op), first_op)
        pairs.append(pair(saves, stem))
        assert snapshot(first_op)['candidates'] == pairs
        foreign = saves/'Other.ess'
        foreign.write_bytes(b'foreign')
        incomplete(snapshot(first_op), first_op)
        foreign.unlink()
        displaced = probe.rename(saves.parent/'held.probe')
        probe.write_bytes(displaced.read_bytes())
        incomplete(snapshot(first_op), first_op)
        displaced.replace(probe)
        for index in range(1, count):
            pairs.append(pair(saves, stem + '_' + str(index)))
        if count == 8:
            extra = stem + '_8'
            pair(saves, extra)
            incomplete(snapshot(first_op), first_op)
            for ext in ('.ess', '.skse'):
                (saves/(extra + ext)).unlink()
    busy.unlink()
    seen = snapshot(first_op)
    assert seen['complete'] and seen['pairs'] == [] and seen['candidates'] == pairs, seen
    if pairs:
        for mismatch in ([], [dict(pairs[0], skseBytes=1)] + pairs[1:],
                         [dict(pairs[0], essSha256='1'*64)] + pairs[1:]):
            assert not confirm(first_op, mismatch)['ready']
        assert api('environment')['state'] == 'awaitingCheckpoint'
    result = confirm(first_op, pairs)
    assert result['ready'] and owned(result)['checkpointLaunchOperationId'] == first_op, result.get('error')
    assert owned(api('environment'))['pairs'] == pairs
    assert not confirm(first_op, pairs)['ready']
    if pairs:
        displaced = skse.rename(saves.parent/'held.skse')
        skse.write_bytes(displaced.read_bytes())
        assert not dispatch()[0]['ready']
        displaced.replace(skse)
        # The content is still present. A new provider with the same bytes
        # cannot replace the original DevBench file before restart.
        devbench = profiles.parent/'mods/Основа/SKSE/Plugins/devbench.dll'
        other = profiles.parent/'overwrite/SKSE/Plugins/devbench.dll'
        other.parent.mkdir(parents=True, exist_ok=True)
        other.write_bytes(devbench.read_bytes())
        assert not dispatch()[0]['ready']
        other.unlink()

    again, second_op = dispatch()
    assert again['ready'] and first_op != second_op
    current = snapshot(second_op)
    assert current['pairs'] == pairs and current['checkpointLaunchOperationId'] == first_op
    assert current['launchOperationId'] == second_op
    assert not confirm(first_op, pairs)['ready']
    refuse_restore()
    assert confirm(second_op, pairs)['ready']
    prior = {p.name: p.read_bytes() for p in saves.iterdir() if p != probe}
    if pairs:
        refuse_restore()
    for invalid in (None, {}, dict(checkpointLaunchOperationId=first_op, pairs=pairs),
                    dict(checkpointLaunchOperationId=second_op, pairs=pairs, directory=str(saves)),
                    dict(checkpointLaunchOperationId=second_op, pairs=[]),
                    dict(checkpointLaunchOperationId=second_op, pairs=pairs[::-1] if len(pairs) > 1 else [None])):
        denied = api('environment/restore', changed(first, target, lease, saveReceipt=invalid))
        assert not denied['ready'] and denied['profile'] == target and saves.is_dir()
    assert api('environment')['ready'] and owned(api('environment'))['pairs'] == pairs
    client_dir = profiles.parent.parent/'runs'/lease/'saves'
    fields = handoff(client_dir, saves, second_op, pairs)
    reply = api('environment/restore', changed(first, target, lease, **fields))
    assert reply['state'] == 'restored' and reply['ready'], reply.get('error')
    state = owned(reply)
    assert state['pairs'] == pairs and state['mapping'] == mapping
    assert state['clientReceiptAccepted'] is bool(pairs) and Path(state['localDirectory']) == saves
    assert state['checkpointLaunchOperationId'] == second_op
    assert not any(k.startswith('archive') for k in state) and not saves.exists()
    assert owned(api('environment')) == state and contents(profiles) == before
    assert not list(profiles.parent.rglob('environment-results'))
    if pairs:
        assert {p.name: p.read_bytes() for p in client_dir.iterdir()} == prior
        assert not api('environment/restore', body(first, 'Original', lease))['ready']
    assert owned(api('environment/restore', changed(first, 'Original', lease, **fields))) == state
    print(runtime, count, 'pairs, two dispatches, live observations, checkpoint and client handoff OK')


def retry(api, first, profiles, runtime):
    before = contents(profiles)
    request = prepare(first, runtime)
    target, lease = request['testProfile'], request['leaseId']
    run = target[9:]
    saves = profiles/target/'saves'
    assert api('environment/prepare', request)['ready']
    dispatch = changed(first, target, lease, callerRunId=run)
    assert api('test/dispatch', dispatch)['ready']
    verified = pair(saves, attempt(run))
    confirm = changed(first, target, lease, launchOperationId=dispatch['operationId'], pairs=[verified])
    assert api('environment/checkpoint', confirm)['ready']
    expected = contents(saves)
    client_dir = profiles.parent.parent/'runs'/lease/'saves'
    fields = handoff(client_dir, saves, dispatch['operationId'], [verified])
    for key in ('essSha256', 'skseSha256', 'saveStem', 'essBytes', 'skseBytes'):
        invalid = {**fields['saveReceipt'], 'pairs': [{**verified, key: 1}]}
        assert not api('environment/restore', changed(first, target, lease, saveReceipt=invalid))['ready']
        assert contents(saves) == expected
    source = saves/(attempt(run) + '.skse')
    # A receipt does not authorize deleting an identical replacement.
    saved = source.rename(profiles.parent/'prior.bin')
    source.write_bytes(saved.read_bytes())
    replaced = contents(saves)
    assert replaced != expected
    denied = api('environment/restore', changed(first, target, lease, **fields), 500)
    assert denied['recoveryRequired'] and not denied['ready'] and contents(saves) == replaced
    saved.replace(source)
    assert contents(saves) == expected
    assert denied['profile'] == 'Original'
    # Guard acquisition must be all-or-nothing, including on recovery.
    with source.open('rb'):
        denied = api('environment/restore', changed(first, 'Original', lease, **fields), 500)
        assert denied['recoveryRequired'] and not denied['ready']
        assert contents(saves) == expected
    assert not api('environment/restore', body(first, 'Original', lease))['ready']
    assert contents(saves) == expected and (client_dir/source.name).read_bytes() == source.read_bytes()
    result = api('environment/restore', changed(first, 'Original', lease, **fields))
    assert result['ready'] and owned(result)['clientReceiptAccepted']
    assert contents(profiles) == before and not list(profiles.parent.rglob('environment-results'))
    print(runtime, 'withheld mismatched receipts and preserved replaced or locked saves until recovery')


def client(api, first, profiles, runtime, port, token, source=SOURCE, guards=None, staging_only=False, **options):
    from unittest.mock import patch
    from skyrim_autotest import bridge_environment as protocol, native, transport
    from skyrim_autotest.session_guard import Blocked
    before = contents(profiles)
    key = profiles.parent.parent/'owned-test.key'
    key.write_text(token, encoding='ascii')
    edition = 'se' if runtime == 'se' else 'vr'
    cfg = dict(bridge_port=port, bridge_token=str(key), game_edition=edition)
    if runtime == 'vr-hardware':
        cfg['vr_hardware'] = True
    run = '20261231-201102-' + token_hex(3)
    target = 'Autotest-' + run
    state = dict(configuration=cfg, owned=[], testProfileName=target, id=run, preflight=dict(profile=source))
    cfg.update(profiles=str(profiles), mo2=str(profiles.parent))
    run_dir = profiles.parent.parent/'runs'/run
    run_dir.mkdir(parents=True)
    session = SimpleNamespace(state=state, dir=run_dir, save=lambda: None)
    manager = native.identity(first['mo2Pid'])
    if guards:
        from skyrim_autotest import bridge_readiness as checks
        root = profiles.parent
        state['scenario'] = dict(requireSaveCustody=True)
        cfg['vfs_pins'] = [dict(path=name, real=str(root/'mods/Основа'/name),
                                sha256=sha256((root/'mods/Основа'/name).read_bytes()).hexdigest())
                           for name in guards['pluginOrder']['active']]
        if not staging_only:
            path = 'SKSE/Plugins/devbench/config.json'
            real = root/'mods/Основа'/path
            cfg['vfs_pins'].append(dict(path=path, real=str(real), sha256=sha256(real.read_bytes()).hexdigest()))
        cfg.update(mods=str(root/'mods'), overwrite=str(root/'overwrite'), required_mods=guards['requiredMods'],
                   bridge_environment=protocol.SCHEMA, allow_owned_save_load=True,
                   plugin_order_pins=guards['pluginOrder'])
        verified, lookup, pins = checks.source(state, first, manager, 'Original', token)
        assert verified == guards and state['preflight']['sourceDevBench']['sha256'] == CONFIG['devbenchSha256']
        assert lookup['sourceOrder']['orderSha256'] == options['order_sha256']
        options.update(readiness=(verified, lookup), vfs_pins=pins)
        if staging_only:
            options['staged_plugins'] = [state['preflight']['registeredDevBenchConfig']]
        else:
            assert 'registeredDevBenchConfig' not in state['preflight']
    protocol.prepare(session, first, manager, token, original_profile='Original', owned_saves=CONFIG, **options)
    protocol.verify(state, token, transport.request, 10)
    lease = state['environmentLease']
    saves = profiles/target/'saves'
    if staging_only:
        # An inert dispatch has no game lifetime. Do not invent provenance
        # for a DevBench rewrite. Verify authorization and return without it.
        call = changed(first, target, lease['leaseId'], callerRunId=run)
        assert api('test/authorize', call)['ready']
        protocol.restore(session)
        assert lease['state'] == 'restored' and contents(profiles) == before
        return
    observed = []
    for index in range(2):
        call = changed(first, target, lease['leaseId'], callerRunId=run)
        operation = call['operationId']
        assert api('test/dispatch', call)['ready']
        if guards:
            check = checks.check_probe(state, lease['mapping']['marker'], token)
            assert check['physicalProbeAbsent'] and check['leaseId'] == lease['leaseId']
        if not index:
            # The game can finish the ESS before SKSE finishes the co-save.
            # A generic refusal would abort an otherwise valid running test.
            stem = attempt(run) + '_01'
            busy = profiles.parent/'game/simulated-running'
            busy.touch(exist_ok=False)
            try:
                (saves/(stem + '.ess')).write_bytes(b'TESV_SAVEGAME' + stem.encode())
                live = api(query(lease['leaseId'], operation))
                assert live['state'] == 'running' and live['ready'] is False
                incomplete(owned(live), operation)
                try:
                    protocol.save_candidates(session, token, operation)
                except protocol.IncompleteSnapshot:
                    pass
                except Blocked as error:
                    raise AssertionError('client treated a pending co-save as a final refusal') from error
                else:
                    raise AssertionError('client accepted incomplete snapshot')
                (saves/(stem + '.skse')).write_bytes(b'SKSE' + stem.encode())
                current = protocol.save_candidates(session, token, operation)
                assert len(current) == 1 and current[0]['saveStem'] == stem
            finally:
                busy.unlink()
        candidates = protocol.save_candidates(session, token, operation)
        if not index:
            assert candidates == current
        assert len(candidates) == 1 and (not index or observed == candidates)
        observed = candidates
        state['ownedSaves'] = {item['saveStem']: dict(
            stem=item['saveStem'], completed=True, ownedByAttempt=True,
            files={ext: dict(bytes=item[ext + 'Bytes'], sha256=item[ext + 'Sha256']) for ext in ('ess', 'skse')})
            for item in observed}
        lease['launchOperationId'] = operation
        calls = []
        send = transport.request

        def lose_reply(port, route, *args, **kwargs):
            response = send(port, route, *args, **kwargs)
            if route == 'environment/checkpoint':
                calls.append(route)
                if not index:
                    assert response['operation']['state'] == 'succeeded'
                    raise OSError('simulated lost response after confirmed save checkpoint')
            return response

        with patch.object(transport, 'request', lose_reply):
            protocol.checkpoint(session, token, operation, candidates)
            protocol.checkpoint(session, token, operation, candidates)
        assert calls == ['environment/checkpoint'] and lease['checkpointLaunchOperationId'] == operation
        protocol.verify(state, token, transport.request, 10)
    if guards:
        restores = []
        def lose_restore(port, route, *args, **kwargs):
            response = send(port, route, *args, **kwargs)
            if route == 'environment/restore':
                restores.append(route)
                assert response['operation']['state'] == 'succeeded'
                raise OSError('simulated lost final restore response')
            return response

        with patch.object(transport, 'request', lose_restore):
            try:
                protocol.restore(session)
            except (OSError, Blocked):
                protocol.restore(session)
        assert len(restores) == 1 and state['saveCustody']['status'] == 'unchanged'
    else:
        protocol.restore(session)
    result = session.dir/'saves'
    assert lease['clientReceiptAccepted'] and not list(profiles.parent.rglob('environment-results'))
    assert lease['state'] == 'restored' and owned(api('environment'))['pairs'] == observed
    for ext in ('ess', 'skse'):
        data = (result / (observed[0]['saveStem'] + '.' + ext)).read_bytes()
        assert sha256(data).hexdigest() == observed[0][ext + 'Sha256']
    assert contents(profiles) == before
    print(runtime, 'Autotest prepare, candidates, two checkpoints with one lost reply, verify, restore OK')


if __name__ == '__main__':
    exe = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) > 2:
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
    stock = Path(sys.argv[3]).resolve(strict=True) if len(sys.argv) > 3 else None
    for edition in ('se', 'vr'):
        with running(exe, edition) as (api, port, token, first, profiles):
            denied(api, first, profiles, edition)
            runtime = 'se' if edition == 'se' else 'vr-hardware'
            exercise(api, first, profiles, runtime, 0)
            exercise(api, first, profiles, runtime, 8 if edition == 'se' else 1)
            retry(api, first, profiles, runtime)
            if len(sys.argv) > 2:
                client(api, first, profiles, runtime, port, token)
            if edition == 'vr' and stock:
                data = stock.read_bytes()
                assert sha256(data).hexdigest() == STOCK
                (profiles.parent/'game/openvr_api.dll').write_bytes(data)
                runtime = 'vr-virtual'
                exercise(api, first, profiles, runtime, 1)
                client(api, first, profiles, runtime, port, token)

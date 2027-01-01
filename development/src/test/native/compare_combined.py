"""Exercise combined native options in a temporary HTTP model. No game or MO2."""
from pathlib import Path
import sys
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import SELECTION, SUBSET, SOURCE, body, contents, running
from compare_resources import PREFERENCES, STOCK, digest, pin, plugin, register, resource
from compare_saves import DEV, attempt, changed, client, handoff, owned, pair, prepare, provider, query
from compare_screenshots import locked, screen


def combined(exe, runtime, client_path=None, stock=None):
    se, virtual = runtime == 'se', runtime == 'vr-virtual'
    with running(exe, 'se' if se else 'vr') as (api, port, token, first, profiles):
        root = profiles.parent
        app, overwrite = root/'game', root/'overwrite'
        prior_image = app/'ScreenShot2.bmp'
        prior_image.write_bytes(b'keep image')
        # The original provider, registered copy and VFS expectation must
        # stay distinct even if they happen to have the same file name.
        provider(profiles).write_bytes(b'prior version')
        dev = resource(root/'candidate.bin', 'Dev', DEV, 'stagedPlugin',
                       destination='SKSE/Plugins/devbench.dll')
        regs = [dev, plugin(root, 'Observer')]
        resources = list(map(pin, regs))
        source = SUBSET if se else SOURCE
        request = dict(prepare(first, runtime), stagedPlugins=resources, sourceProfile=source,
                       screenshots={'mode': 'native'})
        options = dict(staged_plugins=resources)
        if se:
            order = api('environment?' + urlencode(dict(sourceProfile=source)))['sourceOrder']
            request.update(copiedProfileMods=SELECTION, orderSha256=order['orderSha256'])
            options.update(copied_profile_mods=SELECTION)
        if virtual:
            raw = stock.read_bytes()
            assert digest(raw) == STOCK
            (app/'openvr_api.dll').write_bytes(raw)
            calibration = resource(root/'height.ini', 'Calibration', PREFERENCES)
            regs.append(calibration)
            spec = dict(resourceId=calibration['resourceId'], sourceSha256=calibration['sha256'])
            request.update(activationHandStartupFixture=True, vrCalibration=spec)
            options.update(vr_calibration=spec)
        register(root/'runtime/MO2ApIBridge/environment-resources.json', *regs)
        target, lease = request['testProfile'], request['leaseId']
        run = target[9:]
        saves = profiles/target/'saves'
        protected = [profiles, root/'mods', overwrite, root/'data', app]
        original = list(map(contents, protected))
        # DevBench is pinned by two features. It consumes one slot, while
        # virtual VR reserves two extra paths. Refuse overflow before writes.
        available = first['capabilities']['vfsBatchPathLimit'] - 2 - 2 * virtual
        pins = [dict(path=f'Scripts/missing-{n}.pex', absent=True) for n in range(available+1)]
        refused = api('environment/prepare', dict(request, **body(first), vfsPins=pins))
        assert not refused['ready'] and not refused['recoveryRequired'] and 'VFS' in refused['error']
        assert original == list(map(contents, protected))
        result = api('environment/prepare', dict(request, vfsPins=pins[:-1]))
        assert result['ready'], result.get('error')
        proof = result['evidence']
        assert proof['profileReady'] and proof['vfsReady'] and owned(result)['probeVerified']
        assert proof['vfs']['checked'] == first['capabilities']['vfsBatchPathLimit']
        assert len(proof['stagedPlugins']) == 2 and all(row['vfsVerified'] for row in proof['stagedPlugins'])
        if se:
            assert proof['profile']['activationVerified']
        if virtual:
            for field in ('vrCalibration', 'activationHandStartupFixture'):
                assert proof['profile'][field]['preferencesVerified']
        pairs = []
        for index in range(2):
            locked(prior_image)
            call = changed(first, target, lease, callerRunId=run)
            assert api('test/dispatch', call)['ready']
            operation = call['operationId']
            if not index:
                pairs.append(pair(saves, attempt(run)))
            state = api(query(lease, operation))
            assert state['state'] == 'awaitingCheckpoint' and not state['ready']
            assert owned(state)['complete'] and owned(state)['candidates'] == pairs
            confirm = changed(first, target, lease, launchOperationId=operation, pairs=pairs)
            confirmed = api('environment/checkpoint', confirm)
            assert confirmed['ready'] and owned(confirmed)['checkpointLaunchOperationId'] == operation
            assert screen(confirmed) == screen(result) and confirmed['evidence']['stagedPlugins'] == proof['stagedPlugins']
        locked(prior_image)
        fields = handoff(root.parent/'runs'/lease/'saves', saves, operation, pairs)
        reply = api('environment/restore', changed(first, target, lease, **fields))
        assert reply['ready'] and reply['evidence']['profileRestored']
        assert owned(reply)['clientReceiptAccepted'] and owned(reply)['pairs'] == pairs
        assert screen(reply)['originalsVerified'] and not screen(reply)['protectionActive']
        assert all(row['removed'] and row['vfsRestored'] for row in reply['evidence']['stagedPlugins'])
        assert not (profiles/target).exists() and original == list(map(contents, protected))
        print(runtime, 'combined lease at path limit, two checkpoints, client save receipt and exact return OK')
        if client_path:
            client(api, first, profiles, runtime, port, token, source, **options)
            assert original == list(map(contents, protected))


if __name__ == '__main__':
    exe = Path(sys.argv[1]).resolve(strict=True)
    client_path = Path(sys.argv[2]).resolve(strict=True) if len(sys.argv) > 2 else None
    if client_path:
        sys.path.insert(0, str(client_path))
    combined(exe, 'se', client_path)
    combined(exe, 'vr-hardware', client_path)
    if len(sys.argv) > 3:
        combined(exe, 'vr-virtual', client_path, Path(sys.argv[3]).resolve(strict=True))

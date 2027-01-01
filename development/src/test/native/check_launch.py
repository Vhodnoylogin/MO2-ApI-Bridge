"""Exercise the native run registry with one purpose-built, noninteractive Win32 executable."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4
from urllib.parse import urlencode
from check_changes import idle


def check(base, request, first, profile):
    from skyrim_autotest import launch_lineage
    assert base.name in ('native-test-se', 'native-test-vr') and Path(first['profilesPath']) == base/'profiles'
    launch_lineage.require_dispatch_capabilities(first)
    tool = base / 'bridge-probe.exe'
    assert tool.is_file() and tool.resolve() == tool and profile == 'Bridge Native'
    boot = first['serverBootId']
    opts = dict(expectedServerBootId=boot, expectedProfile=profile, expectedInstance=first['instanceId'])
    args = dict(opts, binary=str(tool), callerRunId='private-run', cwd=str(base),
                iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')
    idle(request, profile)
    assert request('run', dict(opts, binary=str(tool)))['reason'] == 'danger'
    request('run', dict(args, expectedProfile='other'), 400)
    request('run', dict(args, args=[], argv=[]), 400)
    assert not request('run', dict(args, leaseId=uuid4().hex))['applied']
    assert not request('procs')['procs']

    def retained(key):
        return next(row for row in request('procs')['procs'] if row['key'] == key)

    def drive(index, body):
        key = f'{boot}:p{index}'
        stop = monotonic() + 8
        while monotonic() < stop:
            if any(row['key'] == key for row in request('procs')['procs']):
                rows = request('windows?' + urlencode({'key': key}))['windows']
                owned = [row for row in rows if row['class'] == 'BridgeNativeFixture']
                if owned:
                    break
            sleep(.06)
        else:
            raise AssertionError(('Window never seen', request('procs')))
        window, = owned
        row = retained(key)
        assert row['alive'] and row['operationId'] == body['operationId'] and row['what'] == tool.name, row
        assert row['process']['role'] == 'tool' and Path(row['process']['path']) == tool
        assert row['gameChildren'] == [] and row['gameExitStatus'] == 'unknown'
        assert request('ping')['busy'] is not None
        command = dict(opts, key=key, hwnd=window['hwnd'], action='click', button='Confirm')
        request('window', dict(command, key='stale'), 400)
        request('window', dict(command, button='unavailable'), 400)
        if index == 1:
            assert request('window', command)['button'] == '&Confirm'
        else:
            assert request('window', dict(command, action='close'))['did'] == 'close'
        return key

    for index, code in [(1, 24), (2, 23)]:
        body = dict(args, operationId=uuid4().hex, wait=index == 2, timeout=16, argv=[])
        with ThreadPoolExecutor(max_workers=1) as worker:
            started = worker.submit(request, 'run', body)
            try:
                key = drive(index, body)
            finally:
                result = started.result(25)
                idle(request, profile)
        assert result['key'] == key and result['processHandleOwned'] and result['started'] and result['applied']
        assert request('run', body) == result
        assert result['operation']['id'] == result['operationRecordId']
        final = retained(key)
        assert final['alive'] is False and final['exit'] == code, final
        assert final['process']['exitTime'] >= final['process']['creationTime'] > 0
        assert request('windows?' + urlencode({'key':key}))['reason'] == 'processIdentity'
        latest = request('operations?' + urlencode({'id':result['operationRecordId']}))
        assert latest['launch'] == final and latest['result'] == result['operation']['result']
        if body['wait']:
            assert result['waitedBy'] == 'WaitForSingleObject' and result['exit'] == code
    fast = request('run', dict(args, operationId=uuid4().hex, argv=['--quick'], wait=True, timeout=.001))
    assert fast['waitedBy'] == 'WaitForSingleObject' and fast['key'] == boot + ':p3'
    idle(request, profile)
    assert retained(fast['key'])['exit'] == 26
    assert len(request('procs')['procs']) == 3
    print('Autotest launch contract; three tool handles, button, close, wait, timeout and idempotency OK', flush=True)


def environment_tool(base, request, state, row, manager, verify):
    """Only the private, byte-identical stand-in may occupy the registered tool slot."""
    from skyrim_autotest import launch_receipts as receipts
    assert base.name in ('native-test-se', 'native-test-vr')
    game = base.parent/'game-copy'
    assert game.resolve() == game and (base.parent/'test-loader-only').is_file()
    edition = base.name[-2:]
    stand_in = game / receipts.TARGETS[edition]['loader']
    probe = base/'bridge-probe.exe'
    assert probe.is_file() and 0 < probe.stat().st_size < 1048576
    assert probe.read_bytes() == (Path(__file__).resolve().parents[4]/'target/native/bridge-probe.exe').read_bytes()
    assert stand_in.resolve() == stand_in and Path(row['evidence']['launcher']['binary']) == stand_in
    source = stand_in
    if row['evidence']['rootBuilder']['mode'] == 'copy-5.1.1':
        source = base / 'mods/Lower/Root/sksevr_loader.exe'
        assert source.resolve() == source and not stand_in.exists()
    session = request('session?include=ping')
    profile = row['profile']
    assert session['mo2Pid'] == manager['pid'] and session['ping']['profile'] == profile
    assert session['capabilities']['launchOperationEvidence']
    watchdog = (base/'plugins/file_watchdog/__init__.py').is_file()
    generate = (base.parent/'test-fw-output').is_file()
    assert not generate or watchdog
    archives = set()
    states = []
    for case in ('drift', 'first', 'retry'):
        reservation = receipts.reserve('fixture-' + case, session, manager, profile)
        body = receipts.run_body(state, reservation)
        assert body['leaseId'] == row['leaseId'] and body['binary'] == 'SKSE'
        assert source.read_bytes() == probe.read_bytes()
        assert source == stand_in or not stand_in.exists()
        if case == 'drift':
            extra = game / ('drift-' + uuid4().hex)
            with extra.open('xb') as stream:
                stream.write(b'test')
            try:
                result = request('run', body)
                assert result['applied'] is False and result['state'] == 'blocked', result
                assert not request('procs')['procs']
            finally:
                assert extra.resolve() == extra and extra.read_bytes() == b'test'
                extra.unlink()
            continue
        try:
            result = request('run', body)
            assert result['started'] and result['processHandleOwned'] and result['applied'], result
            identifier = receipts._operation_id(result['operation'], reservation)
            cfg = {'game':str(game), 'edition':edition}
            states.append(receipts._loader(result, reservation, identifier, cfg))
            assert request('run', body) == result
            if source != stand_in or watchdog:
                pending = request('environment')
                assert pending['leaseId'] == row['leaseId'] and pending['profile'] == profile
                assert pending['state'] == 'restoring' and not pending['ready'] and not pending['recoveryRequired'], pending
                assert pending['reason'] == 'deploymentReturnPending' and request('ping')['busy'] is not None
                verify()
        finally:
            idle(request, profile)
        final = request('operations?' + urlencode({'id':identifier}))
        retained = receipts._retained_launch(request('procs'), reservation)
        assert retained == final['launch'] and retained['exit'] == 27 and not retained['gameChildren'], retained
        assert receipts._loader(retained, reservation, identifier, cfg) == states[-1]
        ready = request('environment')
        assert ready['ready'], (ready.get('state'), ready.get('error'))
        if watchdog:
            assert session['capabilities']['fileWatchdogSort'] == 'fw-sort/1'
            assert result['fileWatchdog']['state'] == 'pending'
            receipt = retained['fileWatchdog']
            assert ready['evidence']['fileWatchdogRun'] == receipt
            if generate:
                from check_watchdog import verify as check_sort
                check_sort(base, profile, retained, row['leaseId'])
                assert receipt['overwriteFiles'] == 5 and not receipt['stagingFiles']
                assert receipt['archiveDirectory'] not in archives
                archives.add(receipt['archiveDirectory'])
            else:
                assert receipt['state'] == 'noOutput' and receipt['verified']
                assert receipt['stagingFiles'] == receipt['overwriteFiles'] == 0
        else:
            assert 'fileWatchdog' not in retained and 'fileWatchdogSort' not in session['capabilities']
        if source != stand_in:
            assert not stand_in.exists() and not list((base/'plugins/data/RootBuilder').rglob('BuildData.json'))
    assert len(states) == 2 and states[0][0] != states[1][0] and states[0][1] != states[1][1]
    from check_watchdog import windows
    windows(base, 2 if generate else 0)
    print('Autotest lease-bound stand-in, predispatch drift, two distinct receipts and replay OK', flush=True)

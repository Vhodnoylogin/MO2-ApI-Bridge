"""Replay direct model calls against a private native server, never an installed manager."""
import argparse
import ctypes
from http.client import HTTPConnection
import json
from pathlib import Path
import re
from secrets import token_hex
import sys
from time import monotonic, sleep
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import running, contents, body, SOURCE
from compare_saves import prepare, provider, attempt, pair, owned, query, handoff
from compare_resources import STOCK, digest


def documented_calls(session, profile, lease):
    """Submit the JSON from the shipped instructions, including the risk acknowledgement."""
    manual = (Path(__file__).resolve().parents[3] / 'src/main/plugin_mo2aibridge/API.md').read_text(encoding='utf-8')
    fields = dict(instance=session['instanceId'], boot=session['serverBootId'], original='Original',
                  source='Original', run=profile.removeprefix('Autotest-'), lease=lease,
                  prepareId=token_hex(16), launchId=token_hex(16), restoreId=token_hex(16))

    def example(step):
        marker = f'<!-- model:{step} -->\n```json\n'
        assert manual.count(marker) == 1
        payload = json.loads(manual.split(marker)[1].split('\n```', 1)[0])
        return {k: re.sub(r'<(\w+)>', lambda m: fields[m[1]], v) if isinstance(v, str) else v
                for k, v in payload.items()}

    return example('prepare'), example('run'), example('restore')


def birth(pid):
    """Independent Windows FILETIME. No float conversion."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, pid))
    assert handle
    try:
        times = [ctypes.c_uint64() for _ in range(4)]
        assert kernel.GetProcessTimes(handle, *map(ctypes.byref, times))
        return str(times[0].value)
    finally:
        kernel.CloseHandle(handle)


def wait(sample, timeout=12):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = sample()
        if value:
            return value
        sleep(.03)
    raise TimeoutError('No matching bound observation')


def exercise(exe, runtime, stock=None):
    edition = 'se' if runtime == 'se' else 'vr'
    observer = 'observer-' + token_hex(16)
    with running(exe, edition, observer=observer, probe_loader=True) as (api, port, token, first, profiles):
        # Refuse before any /run if an older or misplaced host seeded real loader names.
        parent = profiles.parent/'game/bridge-loader-probe.exe'
        assert parent.read_bytes() == (exe.parent/'process_probe.exe').read_bytes()
        assert not list(parent.parent.glob('skse*_loader.exe'))
        if runtime == 'vr-virtual':
            data = stock.read_bytes()
            assert digest(data) == STOCK
            (profiles.parent/'game/openvr_api.dll').write_bytes(data)
        assert first['mo2CreationTimeText'] == birth(first['mo2Pid'])
        assert len(first['instanceId']) == 64 and len(first['serverBootId']) == 32
        assert first['ping']['game'] == ('SkyrimVR' if edition == 'vr' else 'SkyrimSE')
        assert first['capabilities']['downloadActivity'] == 'mo2-download-state/1'
        for key, value in dict(observerAccess=True, launchBinding='lease-process/1',
                              launchStatus='bound-launch/1', operationLookup='route-operation/1',
                              environmentReservation='manager-reservation/1').items():
            assert first['capabilities'][key] == value
        before = contents(profiles)
        base = dict(expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId'])
        seen = set()

        def observe(route, expected=200):
            conn = HTTPConnection('127.0.0.1', port, timeout=5)
            try:
                conn.request('GET', '/' + route, headers={'X-Token':observer})
                reply = conn.getresponse()
                assert reply.status == expected and reply.getheader('X-Bridge-Access') == 'observer'
                return json.loads(reply.read())
            finally:
                conn.close()

        def downloads(expected):
            def sample():
                row = observe('ping')['downloadActivity']
                assert row['schema'] == 'mo2-download-state/1'
                assert row['serverBootId'] == first['serverBootId'] and row['instanceId'] == first['instanceId']
                assert row['pid'] == first['mo2Pid'] and str(row['birth']) == first['mo2CreationTimeText']
                assert row['closeBlocked'] is (row['state'] != 'idle') and row['updatedTickMs'] > 0
                return row if row['state'] == expected else None
            return wait(sample)

        def check(reserved, active):
            session = observe('session?include=ping')
            ping = session['ping']
            assert session['mo2CreationTimeText'] == first['mo2CreationTimeText']
            assert session['instanceId'] == base['expectedInstance'] and session['serverBootId'] == base['expectedServerBootId']
            assert ping['environmentReserved'] is reserved and ping['programsActive'] is active, ping
            assert ping['researchActive'] is False and ping['dialogsActive'] is False
            assert ping['busyKnown'] and (ping['busy'] is None) == (not active)
            assert session['mutation'] is None and session['mo2ClosePending'] is False
            state = ping['downloadActivity']
            assert state['state'] == 'idle' and state['closeBlocked'] is False
            assert state['seq'] == idle['seq'] and state['updatedTickMs'] >= idle['updatedTickMs']

        def lost(route, payload):
            # Discard the *entire* response, including the server ID, on each write.
            record = payload['operationId']
            assert record not in seen
            seen.add(record)
            conn = HTTPConnection('127.0.0.1', port, timeout=5)
            try:
                conn.request('POST', '/' + route, json.dumps(payload).encode(),
                             headers={'X-Token':token, 'Content-Type':'application/json'})
            finally:
                conn.close()

            def locate():
                path = 'operations?' + urlencode(dict(base, route='/' + route, operationId=record))
                request = HTTPConnection('127.0.0.1', port, timeout=5)
                try:
                    request.request('GET', '/' + path, headers={'X-Token':token})
                    reply = request.getresponse()
                    row = json.loads(reply.read())
                    if reply.status == 404:
                        assert row['code'] == 'operationNotObserved'
                        return None
                    assert reply.status == 200 and reply.getheader('X-Bridge-Access') == 'full'
                    assert row['serverBootId'] == first['serverBootId'] and row['route'] == '/' + route
                    assert row['operationId'] == record
                    return row if row['terminal'] else None
                finally:
                    request.close()

            row = wait(locate)
            assert row['state'] == 'succeeded' and row['result']['applied'], row.get('result')
            assert 200 <= row['httpStatus'] < 300 and row['id']
            if 'callerRunId' in payload:
                assert row['callerRunId'] == payload['callerRunId']
            return row

        for path in ('operations?id=x', 'procs', 'research/status', 'environment', 'events'):
            api(path, None, 403, observer)
        for path in ('environment/prepare', 'run', 'research/start', 'window', 'session'):
            api(path, {}, 403, observer)
        initial = downloads('idle')
        marker = profiles.parent/'simulated-download'
        marker.touch(exist_ok=False)
        busy = downloads('busy')
        assert busy['active'] == 1 and observe('session?include=ping')['ping']['downloadActivity']['closeBlocked']
        marker.unlink()
        quiet = downloads('settling')
        idle = downloads('idle')
        assert idle['active'] == 0 and initial['seq'] < busy['seq'] < quiet['seq'] < idle['seq']
        assert api('events')['downloadActivity']['seq'] == idle['seq']
        check(False, False)
        assert observe('ping')['profile'] == 'Original'
        provider(profiles)
        request = prepare(first, runtime)
        target, lease = request['testProfile'], request['leaseId']
        run = target.removeprefix('Autotest-')
        order = api('environment?' + urlencode(dict(base, sourceProfile=SOURCE)))
        request.update(orderSha256=order['sourceOrder']['orderSha256'], originalSaves=True, protectConfigs=True)
        row = lost('environment/prepare', request)['result']
        assert row['ready'] and row['state'] == 'prepared' and row['profile'] == target
        assert row['evidence']['profileReady'] and row['evidence']['vfsReady']
        assert api('environment')['leaseId'] == lease
        check(True, False)
        saves = profiles / target / 'saves'
        assert Path(owned(row)['localDirectory']) == saves
        previous, pairs, keys = None, [], set()
        for iteration in range(2):
            launch = dict(body(first, target, lease), callerRunId=run, binary='SKSE', wait=False)
            op = launch['operationId']
            args = dict(base, leaseId=lease, expectedProfile=target, operationId=op)
            url = 'launch/status?' + urlencode(args)
            assert observe(url, 404)['code'] == 'launchNotObserved'
            started = lost('run', launch)
            assert started['result']['started'] and started['result']['processHandleOwned']
            key = started['launch']['key']
            assert key not in keys
            keys.add(key)
            if previous:
                observe(previous, 404)
            previous = url

            def running_child():
                current = observe(url)
                return current if current['launch']['gameAlive'] is True else None

            current = wait(running_child)
            assert set(current) == {'serverBootId','state','route','id','operationId','callerRunId','terminal','launch'}
            assert all(started[k] == v for k, v in current.items() if k != 'launch')
            evidence = current['launch']
            assert evidence['profile'] == target and evidence['leaseId'] == lease and evidence['key'] == key
            assert evidence['instanceId'] == first['instanceId'] and evidence['serverBootId'] == first['serverBootId']
            assert evidence['operationRecordId'] == started['id'] and evidence['operationId'] == op
            assert evidence['callerRunId'] == run and 'fileWatchdog' not in evidence
            loader = evidence['process']
            game, = evidence['gameChildren']
            assert loader['role'] == 'loader' and loader['evidence'] == 'startApplicationHandle'
            assert Path(loader['path']) == parent
            assert loader['creationTimeText'] == str(loader['creationTime'])
            assert game['role'] == 'game' and game['evidence'] == 'parentChain' and game['alive']
            assert game['parentPid'] == loader['pid'] and game['creationTimeText'] == birth(game['pid'])
            assert Path(game['path']) == profiles.parent/'game/bridge-probe.exe'
            assert loader['creationTime'] <= game['creationTime']
            assert wait(lambda: observe(url)['launch']['process']['alive'] is False)
            assert observe(url)['launch']['gameAlive'] is True  # loader exited first
            assert len(api('procs')['procs']) == iteration + 1
            check(True, True)
            assert api('environment')['state'] == 'running'
            for name in args:
                wrong = dict(args, **{name:'other'})
                observe('launch/status?' + urlencode(wrong), 400 if name in base else 404)
                observe(url + '&' + urlencode({name: args[name]}), 400)
                observe(url + '&' + name + '=', 400)
            observe(url + '&route=%2Frun', 400)
            if not iteration:
                pairs.append(pair(saves, attempt(run)))
            wait(lambda: api('environment')['state'] == 'awaitingCheckpoint')
            check(True, False)
            observe(url, 404)
            status = api('operations?' + urlencode(dict(base, route='/run', operationId=op)))
            assert status['launch']['gameAlive'] is False and status['launch']['gameExit'] == 28
            snapshot = owned(api(query(lease, op)))
            assert snapshot['complete'] and snapshot['probeVerified'] and snapshot['candidates'] == pairs
            ack = dict(body(first, target, lease), launchOperationId=op, pairs=pairs)
            lost('environment/checkpoint', ack)
            done = api('environment')
            assert done['state'] == 'prepared' and done['launchOperationId'] == op
            assert owned(done)['checkpointLaunchOperationId'] == op and owned(done)['pairs'] == pairs

        receipt = handoff(profiles.parent.parent/'client'/run/'saves', saves, op, pairs)
        lost('environment/restore', dict(body(first, target, lease), **receipt))
        done = api('environment')
        assert done['state'] == 'restored' and done['leaseId'] == lease and done['profile'] == 'Original'
        assert owned(done)['clientReceiptAccepted'] and done['evidence']['profileRestored']
        assert contents(profiles) == before and not (profiles/target).exists()
        check(False, False)
        observe(previous, 404)
        assert len(seen) == 6 and len(keys) == 2
        print(runtime, 'direct model HTTP: downloads, six lost replies, two retained children, observer scope, checkpoints and restore OK')

        # Independent agent session with no save protocol. A prior receipt
        # still exists for its owner, but can never authorize this lease.
        next_profile = 'Autotest-20270102-100000-' + token_hex(3)
        next_lease = token_hex(16)
        agent, action, restore = documented_calls(first, next_profile, next_lease)
        assert agent['runtime'] == 'se'
        if edition == 'vr':
            agent['runtime'] = request['runtime']
        assert api('environment')['state'] == 'restored'
        assert lost('environment/prepare', agent)['result']['state'] == 'prepared'
        prepared = api('environment')
        assert prepared['state'] == 'prepared' and prepared['ready'] and prepared['leaseId'] == next_lease
        assert prepared['evidence']['profileReady'] and prepared['evidence']['vfsReady']
        observe(previous, 404)
        check(True, False)
        wrong = dict(action, leaseId=lease, operationId=token_hex(16))
        assert api('run', wrong)['applied'] is False
        assert len(api('procs')['procs']) == 2
        record = lost('run', action)
        assert record['result']['started'] and record['result']['processHandleOwned']
        assert record['launch']['leaseId'] == next_lease and record['launch']['profile'] == next_profile
        selector = dict(base, leaseId=next_lease, expectedProfile=next_profile, operationId=action['operationId'])
        url = 'launch/status?' + urlencode(selector)
        assert Path(record['launch']['process']['path']) == parent
        child, = wait(lambda: observe(url)['launch']['gameChildren'])
        assert child['alive'] and child['creationTimeText'] == birth(child['pid'])
        assert wait(lambda: api('environment')['state'] == 'running')
        assert wait(lambda: api('environment')['state'] == 'prepared')
        final = api('environment')
        assert final['ready'] and final['launchOperationId'] == action['operationId']
        assert final['leaseId'] == next_lease and final['profile'] == next_profile
        assert lost('environment/restore', restore)['result']['ready']
        restored = api('environment')
        assert restored['state'] == 'restored' and restored['leaseId'] == next_lease
        assert restored['profile'] == 'Original' and restored['evidence']['profileRestored']
        check(False, False)
        assert contents(profiles) == before and len(seen) == 9 and len(api('procs')['procs']) == 3
        print(runtime, 'agent: three lost replies, foreign lease refused, no save checkpoint, restore OK')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('server', type=Path)
    parser.add_argument('--stock-openvr', type=Path, help='Also test vr-virtual with an unmodified OpenVR fixture')
    params = parser.parse_args()
    executable = params.server.resolve(strict=True)
    for variant in ('se', 'vr-hardware'):
        exercise(executable, variant)
    if params.stock_openvr:
        exercise(executable, 'vr-virtual', params.stock_openvr)

"""Run through the actual Autotest client on the owner's disposable MO2 copy only."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from time import monotonic, sleep, strftime
from urllib.parse import urlencode
from uuid import uuid4
from unittest.mock import patch
import json
import sys

sys.path.insert(0, str(Path(__file__).parent))
from check_host import call
from check_changes import idle


MANAGER_CONFLICTS = {
    'rootLock': ('root_dna', 'rootdna.lock', 'RootDNA operation still active'),
    'foreignRoot': ('root_dna', 'rootdna_manifest.json', 'Another RootDNA profile owns the game root'),
    'watchdogLock': ('file_watchdog', 'fw_operation.lock', 'File Watchdog has an unfinished operation'),
}


@contextmanager
def manager_conflict(base, case):
    """Place one foreign claim in a new profile of the disposable manager only."""
    if case not in MANAGER_CONFLICTS:
        yield
        return

    folder, filename, _ = MANAGER_CONFLICTS[case]
    assert base.resolve() == base and (base.parent / 'test-loader-only').is_file()
    game = base.parent / 'game-copy'
    parent = base / 'plugins' / 'data' / folder / 'profiles'
    assert game.resolve() == game and game.is_dir() and parent.resolve() == parent
    other = parent / ('test-foreign-' + uuid4().hex)
    claim = other / filename
    data = b'pending'
    if case == 'foreignRoot':
        original = json.loads((parent / 'Bridge%20Native' / filename).read_bytes())
        assert original['links'] and Path(original['game_root']) == game
        data = json.dumps(dict(original, profile=other.name)).encode('utf-8')
    other.mkdir()
    try:
        with claim.open('xb') as stream:
            stream.write(data)
        yield
    finally:
        assert claim.resolve() == claim and claim.read_bytes() == data
        claim.unlink()
        other.rmdir()


def run(base, client_root, pid, port, key_path):
    assert base.name in ('native-test-se', 'native-test-vr') and (base/'portable.txt').is_file()
    sys.path.insert(0, str(client_root.resolve()))
    from skyrim_autotest import bridge_environment as client, native, transport
    assert client.installed(base)
    manager = native.identity(pid)
    assert Path(manager['path']) == base / 'ModOrganizer.exe'
    key = key_path.read_text('ascii').strip()
    limited = (key_path.parent / ('research-' + key_path.name)).read_text('ascii').strip()
    for endpoint in ('environment', 'environment/prepare', 'environment/restore'):
        call(port, limited, endpoint, None if endpoint == 'environment' else {}, 403)

    def request(path, args=None, status=200):
        return call(port, key, path, args, status)

    edition = base.name[-2:]
    profile = 'Bridge Native'
    idle(request, profile)
    first = request('session?include=ping')
    assert first['mo2Pid'] == pid and Path(first['profilesPath']) == base / 'profiles'
    assert first['capabilities']['environmentScope'] == client.SCOPE
    assert request('environment')['state'] == 'idle'
    root = base / 'profiles'
    original = root / profile
    files = ('modlist.txt', 'plugins.txt', 'loadorder.txt')

    def hashes():
        return {f: sha256((original/f).read_bytes()).hexdigest() for f in files}

    before = hashes()
    sample = base/'mods/Higher/BridgeNative/тест.txt'
    pins = [dict(path='BridgeNative/тест.txt', sha256=sha256(sample.read_bytes()).hexdigest(), real=str(sample)),
            dict(path='BridgeNative/absent.txt', absent=True)]

    def session():
        name = strftime('Autotest-%Y%m%d-%H%M%S-') + uuid4().hex[:6]
        cfg = dict(game_edition=edition, bridge_token=str(key_path), bridge_port=port)
        if edition == 'vr' and not (base.parent / 'virtual').exists():
            cfg['vr_hardware'] = True
        return SimpleNamespace(state=dict(configuration=cfg, owned=[], testProfileName=name,
                                          preflight=dict(profile=profile)), save=lambda: None)

    receipts = []
    wire = transport.request

    def observe(*args, **kwargs):
        row = wire(*args, **kwargs)
        op = row.get('operation', row)
        if op.get('terminal') and op.get('route') == '/environment/prepare':
            receipts.append(op['result'])
        return row

    def prepare(s, expected, order, **extra):
        receipts.clear()
        with patch.object(transport, 'request', observe):
            client.prepare(s, first, manager, key, original_profile=profile, vfs_pins=expected,
                           order_sha256=order, **extra)

    def restore(s):
        lease = s.state.get('environmentLease')
        if not lease or lease.get('refused'):
            return
        idle(request, request('ping')['profile'])
        row = request('environment')
        if row['state'] not in ('idle', 'restored'):
            assert row['leaseId'] == lease['leaseId'], row
            client.restore(s)
        idle(request, profile)

    def check_return(s):
        assert hashes() == before and not (root / s.state['testProfileName']).exists()
        assert set(x.name for x in root.iterdir()) == names

    def check_retention(directory, expected, bound, lease_id, temporary):
        """An unclaimed file must survive a failed restore without releasing the lease."""
        assert directory.resolve() == directory and directory.is_dir()
        assert directory in (base.parent / 'game-copy', base / 'overwrite')
        stamp = directory / ('rollback-' + uuid4().hex + '.probe')
        contents = b'Foreign file in a disposable copy'
        with stamp.open('xb') as stream:
            stream.write(contents)
            published = stamp.stat()
        try:
            assert not request('environment')['ready']
            body = dict(bound, operationId=uuid4().hex, leaseId=lease_id)
            try:
                reply = wire(port, 'environment/restore', body, token=key)
            except transport.HTTPResponseError as error:
                assert expected in str(error), error
            else:
                op = reply['operation']
                until = monotonic() + 15
                while not op['terminal'] and monotonic() < until:
                    sleep(.1)
                    op = request('operations?' + urlencode(dict(id=op['id'])))
                assert op['state'] == 'failed' and op['httpStatus'] == 500
            current = request('environment')
            assert current['state'] == 'blocked' and current['recoveryRequired']
            assert current['leaseId'] == lease_id and temporary.is_dir()
            assert expected in current['error']
        finally:
            assert stamp.resolve() == stamp and stamp.stat().st_ino == published.st_ino
            assert stamp.read_bytes() == contents
            stamp.unlink()

    names = set(x.name for x in root.iterdir())
    phases = ['stale', 'mismatch', 'success']
    watchdog = (base/'plugins/file_watchdog/__init__.py').is_file()
    dna = (base/'plugins/root_dna/root_dna.py').is_file()
    if watchdog:
        phases.insert(1, 'foreign')
    reduce_se = (edition == 'se' and (base.parent / 'test-loader-only').is_file()
                 and not (base / 'plugins/plugin_python').exists())
    if (base.parent / 'test-loader-only').is_file():
        if watchdog:
            phases.insert(1, 'watchdogLock')
        if dna:
            phases[1:1] = ['rootLock', 'foreignRoot']
    for case in phases:
        s = session()
        temporary = root / s.state['testProfileName']
        order = dict(before)
        expected = [dict(p) for p in pins]
        if case == 'stale':
            order['plugins.txt'] = '0'*64
        elif case == 'mismatch':
            expected[0]['sha256'] = '0'*64
        options = {}
        if reduce_se and case == 'success':
            options['copied_profile_mods'] = dict(
                enabledMods=['Higher'], enabledPlugins=['Skyrim.esm'],
                reason='Exercise forced master persistence across two stand-in launches')
        start = monotonic()
        try:
            try:
                with manager_conflict(base, case):
                    prepare(s, expected, order, **options)
            except Exception as error:
                row = request('environment')
                print('Environment', case, 'reply', str(error)[:130], row.get('state'), row.get('error'), flush=True)
                print('Reason', [r.get('error') for r in receipts], flush=True)
                assert case != 'success' and s.state['environmentLease'].get('refused') and row['state'] == 'idle'
                if case == 'stale':
                    assert receipts[-1]['error'] == 'Stale source profile order'
                elif case in MANAGER_CONFLICTS:
                    assert receipts[-1]['error'] == MANAGER_CONFLICTS[case][2]
                    assert request('procs')['running'] == 0
                elif case == 'foreign':
                    assert 'pre-existing Overwrite' in receipts[-1]['error']
                    known = base/'overwrite/BridgeNative'
                    assert known.resolve() == known and list(known.iterdir()) == [known/'override.txt']
                    assert (known/'override.txt').read_bytes() == b'overwrite'
                    known.rename(base.parent/'confirmed-test-input')
                    idle(request, profile)
                else:
                    assert receipts[-1]['evidence']['vfs']['mismatches'] == 1
                check_return(s)
                continue
            assert case == 'success'
            elapsed = monotonic() - start
            assert temporary.is_dir() and (temporary/'saves').is_dir() and not list((temporary/'saves').iterdir())
            assert (temporary/'archives.txt').is_file()
            start = monotonic()
            client.verify(s.state, key, transport.request, 3)
            verify_seconds = monotonic() - start
            row = request('environment')
            assert row['ready'] and row['profile'] == temporary.name
            evidence = row['evidence']
            if (base.parent / 'game.before').exists():
                assert Path(evidence['launcher']['binary']).parent == base.parent / 'game-copy'
                assert evidence['rootDNA']['enabled'] == dna and evidence['fileWatchdog']['enabled'] == watchdog
                if dna:
                    assert evidence['rootDNA']['activeLinks'] == 1
                if watchdog:
                    assert evidence['fileWatchdog']['enabled'] and evidence['fileWatchdog']['outputs'] == 1
                    assert evidence['fileWatchdog']['inheritedStaging'] is False
                    assert evidence['fileWatchdog']['routing'] == 'isolated-overwrite'
                    assert 'FileWatchdog - ' in (original/'settings.ini').read_text('utf-8-sig')
                    assert 'FileWatchdog - ' not in (temporary/'settings.ini').read_text('utf-8-sig')
                if 'rb' in base.parent.name:
                    assert evidence['rootBuilder']['mode'] == ('copy-5.1.1' if edition == 'vr' else 'se-passive-5.1.1')
            if reduce_se:
                proof = evidence['profile']
                assert proof['activationVerified'] and 'update.esm' in {
                    name.casefold() for name in proof['additionalPrimaryPlugins']}
                pinned = evidence['profileOrder']
                assert proof['copiedProfileMods']['projectedHashes']['loadorder.txt'] != pinned['loadorder.txt']
                assert 'Update.esm' in (temporary / 'loadorder.txt').read_text('utf-8-sig').splitlines()
            vfs = evidence['vfs']
            assert evidence['vfsReady'] and evidence['profileReady']
            count = 4 if row['runtime'] == 'vr-virtual' else len(expected)
            assert vfs['checked'] == count == len(vfs['items']) and vfs['mismatches'] == 0
            assert vfs['items'][0]['winner'] == 'Higher' and vfs['items'][1]['status'] == 'not-found'
            bound = dict(operationId=uuid4().hex, expectedProfile=temporary.name,
                         expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId'],
                         iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')
            assert request('profiles/select', dict(bound, profile=profile))['reason'] == 'environmentBusy'
            assert not request('environment/restore', dict(bound, leaseId=uuid4().hex))['applied']
            if first['capabilities'].get('launchOperationEvidence'):
                for extra in ({}, dict(leaseId=uuid4().hex), dict(leaseId=row['leaseId'])):
                    body = dict(bound, binary=str(base/'bridge-probe.exe'), **extra)
                    body['operationId'] = uuid4().hex
                    refusal = request('run', body)
                    assert not refusal['applied'] and refusal['reason'] == 'environmentRefused', refusal
                assert request('procs')['running'] == 0
            if (base.parent/'test-loader-only').is_file():
                from check_launch import environment_tool
                def after_exit(*args, **kwargs):
                    status = transport.request(*args, **kwargs)
                    if status.get('state') == 'blocked':
                        print('Post-launch check:', status.get('reason'), status.get('error'), flush=True)
                    return status
                environment_tool(base, request, s.state, row, manager,
                                 lambda: client.verify(s.state, key, after_exit, 12))
                if reduce_se:
                    assert pinned == {name: sha256((temporary / name).read_bytes()).hexdigest() for name in files}
                    print('Forced SE masters serialized before the first launch, order still pinned after two', flush=True)
            if (base.parent/'game.before').exists():
                game = base.parent/'game-copy'
                assert game.resolve() == game and game.parent == base.parent
                if watchdog and (base.parent / 'test-loader-only').is_file():
                    check_retention(base / 'overwrite', 'File Watchdog would process pre-existing Overwrite contents',
                                    bound, row['leaseId'], temporary)
                    print('Watchdog output retained after dispatch, recovery required', flush=True)
                check_retention(game, 'Game root was not restored', bound, row['leaseId'], temporary)
                print('Root drift refused, owned lease retained', flush=True)
            print('Environment', row['runtime'], evidence['rootBuilder']['mode'], 'prepare', round(elapsed, 3),
                  'verify', round(verify_seconds, 3), 'VFS', count, 'RootDNA', evidence['rootDNA'].get('enabled'),
                  'Watchdog', evidence['fileWatchdog'].get('enabled'), flush=True)
        finally:
            restore(s)
        check_return(s)
        restored = request('environment')
        assert restored['state'] == 'restored' and restored['ready'] and restored['evidence']['profileRestored']
    print('Environment owner, source order, profile, VFS, refusal and recovery OK', flush=True)


if __name__ == '__main__':
    run(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), Path(sys.argv[5]))

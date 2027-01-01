"""File Watchdog acceptance. Never run this helper against a personal profile."""
from hashlib import sha256
import json
from pathlib import Path
from time import sleep
from urllib.parse import quote, urlencode
from uuid import uuid4
from check_changes import idle


FOLDERS = {
    'SKSE/Plugins/CommunityShaders': 'Community Shaders Output',
    'ShaderCache': 'Community Shaders Output',
    'SKSE/Plugins/FasterFileCopy_cache': 'Faster File Copy Cache',
    'CellOffsets': 'Cell Offsets Cache',
    'BridgeWatchdog': 'Other Overwrite Output',
}


def files(pid):
    for folder, output in FOLDERS.items():
        name = f'{folder}/тест-{pid}.bin'
        yield name, output, name.replace('/', '\\').encode('utf-16-le')


def read(path):
    # The system's MAX_PATH policy also affects the Python test process.
    assert path.is_absolute() and path.drive.endswith(':')
    extended = Path('\\\\?\\' + str(path))
    assert extended.resolve(strict=True) == extended
    return extended.read_bytes()


def windows(base, expected):
    path = base/'watchdog-window.json'
    if not expected:
        assert not path.exists()
        return
    counts = json.loads(read(path))
    assert counts == dict(commands=expected, activated=0, onscreen=0), counts


def verify(base, profile, launch, lease=None):
    assert launch['exit'] == 27 and not launch['gameChildren'], launch
    receipt = launch['fileWatchdog']
    assert receipt['state'] == 'sorted' and receipt['verified'] and receipt['profile'] == profile, receipt
    assert receipt['schema'] == 'fw-sort/1' and receipt['overwriteFiles'] + receipt['stagingFiles'] == 5
    if lease:
        root = Path(receipt['archiveDirectory'])
        assert root.resolve() == root and root.parent == base/'plugins/data/MO2ApIBridge/watchdog-results'/lease
        manifest = root/profile/'managed_routes.json'
        assert not (base/'plugins/data/file_watchdog/profiles'/profile).exists()
        assert not list((base/'mods').glob('FileWatchdog - * - ' + profile))
    else:
        assert 'archiveDirectory' not in receipt
        root = base/'mods'
        manifest = base/'plugins/data/file_watchdog/profiles'/quote(profile, safe='')/'managed_routes.json'
    log = json.loads(read(manifest))
    assert log['version'] == 7 and Path(log['game_identity']['root']) == base.parent/'game-copy'
    assert not list((base/'overwrite').iterdir())
    expected = {}
    for name, output, content in files(launch['pid']):
        mod = f'FileWatchdog - {output} - {profile}'
        path = root/mod/name
        assert read(path) == content, path
        assert not (base.parent/'game-copy/Data'/name).exists()
        expected.setdefault(mod, {})[name] = {'size': len(content), 'sha256': sha256(content).hexdigest()}
    assert set(expected) == set(receipt['outputs'])
    for name, items in expected.items():
        raw = json.dumps(items, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
        assert receipt['outputs'][name] == {'sha256': sha256(raw).hexdigest(), 'files': len(items)}
    print('File Watchdog', profile, launch['pid'], 'staging', receipt['stagingFiles'], 'Overwrite',
          receipt['overwriteFiles'], '4 output mods, 5/5 bytes and hashes', flush=True)
    return receipt


def standard(base, request, first, bound):
    profile = 'Bridge Native'
    job = base.parent
    assert base.name in ('native-test-se', 'native-test-vr') and job.parent.name == 'host-check'
    assert all((job/flag).is_file() for flag in ('test-loader-only', 'test-fw-ordinary', 'test-fw-output'))
    mixed = (job/'test-fw-both').is_file()
    assert not mixed or bound
    assert first['capabilities']['fileWatchdogSort'] == 'fw-sort/1' and first['ping']['profile'] == profile
    assert Path(first['profilesPath']) == base/'profiles' and base.resolve() == base
    image = job/'game-copy'/('sksevr_loader.exe' if base.name.endswith('-vr') else 'skse64_loader.exe')
    assert image.resolve() == image and image.read_bytes() == (base/'bridge-probe.exe').read_bytes()
    assert image.read_bytes() == (Path(__file__).resolve().parents[4]/'target/native/bridge-probe.exe').read_bytes()
    opts = dict(expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId'],
                expectedProfile=profile, iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')
    def dispatch(wait, binary='SKSE'):
        body = dict(opts, binary=binary, operationId=uuid4().hex, wait=wait)
        result = request('run', body)
        assert result['applied'] and result['processHandleOwned'] and result['fileWatchdog']['state'] == 'pending', result
        assert request('run', body) == result
        return body, result

    def receipt(result):
        idle(request, profile)
        launch = request('operations?' + urlencode({'id': result['operation']['id']}))['launch']
        retained = [p for p in request('procs')['procs'] if p['key'] == result['key']]
        assert retained == [launch] and launch['pid'] == result['pid'] and launch['exit'] == 27
        return launch

    foreign = base/'overwrite/unrelated-before.txt'
    with foreign.open('xb') as stream:
        stream.write(b'not generated')
    refused = request('run', dict(opts, binary='SKSE', operationId=uuid4().hex, wait=False))
    assert not refused['applied'] and not refused['started'] and refused['reason'] == 'fileWatchdogRefused', refused
    assert 'empty Overwrite' in refused['fileWatchdog']['reason'] and not request('procs')['procs']
    tool = request('run', dict(opts, binary=str(base/'bridge-probe.exe'), args=['--quick'], wait=True))
    assert tool['exit'] == 26 and 'fileWatchdog' not in tool and read(foreign) == b'not generated'
    idle(request, profile)
    windows(base, 0)
    foreign.rename(job/foreign.name)

    launches = []
    for wait in (False, True):
        body, result = dispatch(wait, str(image) if wait and not bound else 'SKSE')
        pending = request('environment')
        assert pending['state'] == 'restoring' and not pending['ready'], pending
        assert request('run', dict(body, operationId=uuid4().hex))['applied'] is False
        launch = receipt(result)
        sorted_input = verify(base, profile, launch)
        assert sorted_input['stagingFiles'] == (4 if mixed else 5 if bound else 0), sorted_input
        assert request('run', body) == result
        launches.append(launch)
        windows(base, len(launches))
    assert launches[0]['key'] != launches[1]['key']
    for name, output, contents in files(launches[0]['pid']):
        assert read(base/'mods'/f'FileWatchdog - {output} - {profile}'/name) == contents

    # Exit has already happened. A new source or conflicting destination
    # must stop the whole batch before FW changes a file or its journal.
    journal = base/'plugins/data/file_watchdog/profiles'/quote(profile, safe='')/'managed_routes.json'
    previous = read(journal)
    body, result = dispatch(True)
    assert result['exit'] == 27
    sleep(.05)
    collision = (job/'test-fw-collision').is_file()
    if collision:
        path, output, _ = next(files(result['pid']))
        marker = base/'mods'/f'FileWatchdog - {output} - {profile}'/path
        reason = 'Existing File Watchdog output differs: ' + path
    else:
        marker = base/'overwrite/late.txt'
        reason = 'Ambiguous File Watchdog input: late.txt'
    with marker.open('xb') as stream:
        stream.write(b'late writer')
    blocked = receipt(result)['fileWatchdog']
    assert blocked['state'] == 'blocked' and not blocked['verified'] and blocked['recoveryRequired'], blocked
    assert blocked['reason'] == reason and read(marker) == b'late writer' and read(journal) == previous, blocked
    inputs = (base/'mods'/f'FileWatchdog - Runtime Staging Output - {profile}') if bound else base/'overwrite'
    for name, _, contents in files(result['pid']):
        source = base/'overwrite' if mixed and name.startswith('BridgeWatchdog/') else inputs
        assert read(source/name) == contents
    windows(base, 2)
    print('Dirty input, unrelated tool, replay, repeat, hidden UI OK. Blocked', reason, flush=True)

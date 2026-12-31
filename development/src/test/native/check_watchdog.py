"""File Watchdog acceptance. Never run this helper against a personal profile."""
from hashlib import sha256
import json
from pathlib import Path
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
    assert first['capabilities']['fileWatchdogSort'] == 'fw-sort/1' and first['ping']['profile'] == profile
    assert Path(first['profilesPath']) == base/'profiles' and base.resolve() == base
    image = job/'game-copy'/('sksevr_loader.exe' if base.name.endswith('-vr') else 'skse64_loader.exe')
    assert image.resolve() == image and image.read_bytes() == (base/'bridge-probe.exe').read_bytes()
    assert image.read_bytes() == (Path(__file__).resolve().parents[4]/'target/native/bridge-probe.exe').read_bytes()
    opts = dict(expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId'],
                expectedProfile=profile, iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')
    body = dict(opts, binary='SKSE', operationId=uuid4().hex, wait=False)
    result = request('run', body)
    print('stand-in dispatched', result.get('pid'), result.get('fileWatchdog'), flush=True)
    assert result['applied'] and result['processHandleOwned'] and result['fileWatchdog']['state'] == 'pending'
    assert request('run', body) == result
    assert request('run', dict(body, operationId=uuid4().hex))['applied'] is False
    idle(request, profile)
    launch = request('operations?' + urlencode({'id': result['operation']['id']}))['launch']
    assert request('procs')['procs'] == [launch]
    receipt = verify(base, profile, launch)
    assert bool(receipt['stagingFiles']) == bound, receipt

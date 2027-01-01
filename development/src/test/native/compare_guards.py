"""Original files and source resolution under the isolated native HTTP host."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import FIXTURE, SUBSET, body, contents, running
from compare_saves import DEV, changed, client, owned, prepare, provider
from compare_screenshots import locked
from compare_resources import register, resource


def source(api, first, profiles):
    root = profiles.parent
    query = 'environment?' + urlencode(dict(sourceProfile=SUBSET, devbench=1))
    assert first['capabilities']['environmentSourceDevBench'] == 'source-devbench/1'
    api('environment?devbench=1', expected=400)
    api(query + '&devbench=1', expected=400)
    api(query + '&saves=other', expected=400)
    api(query, expected=400)
    expected = dict(sha256=sha256(DEV).hexdigest(), mod='Основа', real=str(provider(profiles)))
    normal = api('environment?' + urlencode(dict(sourceProfile=SUBSET)))['sourceOrder']
    assert 'devbench' not in normal
    row = api(query + '&resources=1')
    assert row['sourceOrder'] == dict(normal, devbench=expected) and row['resources']['state'] == 'absent'
    for folder in ('mods/Лишний', 'game/Data', 'overwrite'):
        other = root/folder/'SKSE/Plugins/devbench.dll'
        other.parent.mkdir(parents=True, exist_ok=True)
        other.write_bytes(DEV)
        api(query, expected=400)
        if folder == 'overwrite':
            path = Path(expected['real'])
            path.unlink()
            assert api(query)['sourceOrder']['devbench'] == dict(expected, real=str(other), mod=None)
            path.write_bytes(DEV)
        other.unlink()
    inactive = root/'mods/Неактивный/SKSE/Plugins/devbench.dll'
    inactive.parent.mkdir(parents=True)
    inactive.write_bytes(DEV)
    assert api(query)['sourceOrder']['devbench'] == expected
    return normal['orderSha256']


def options():
    return dict(protectConfigs=True, originalSaves=True, requiredMods=['Основа'],
                pluginOrder=dict(active=['Base.esm', 'Use.esp'], inactive=['Inactive.esl'], lastActive='Use.esp'))


def exercise(api, first, profiles, edition, port, token, use_client):
    caps = first['capabilities']
    assert caps['environmentConfigProtection'] == 'source-mod-configs/1'
    assert caps['environmentOriginalSaves'] == 'original-saves/1'
    assert caps['environmentProbeCheck'] == 'physical-alias/1'
    runtime = 'se' if edition == 'se' else 'vr-hardware'
    root = profiles.parent
    hashes = source(api, first, profiles)
    game = root/'Documents/My Games'/('Skyrim Special Edition' if edition == 'se' else 'Skyrim VR')
    alias = game/'__MO_Saves'
    protected = [root/'mods/Основа/Settings.INI', root/'mods/Выбрано/tools/motion.TOML',
                 root/'mods/Лишний/nested/prefs.json']
    original = [profiles/'Original/saves/Private.ess', profiles/SUBSET/'saves/Trial.ess',
                game/'Saves/old/Private.skse']
    ignored = [root/'mods/Неактивный/settings.ini', root/'mods/Выбрано/meta.ini', root/'mods/Основа/other.txt']
    for p in protected + original + ignored:
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_bytes(str(p.name).encode())
    before = contents(profiles)
    for field in ('protectConfigs', 'originalSaves'):
        for value in (False, None, 1, {}, 'true'):
            row = api('environment/prepare', dict(prepare(first, runtime), **{field: value}))
            assert not row['ready'] and not row['applied'] and contents(profiles) == before
    outside = root/'unrelated'
    for value in ('../unrelated', str(outside), 'Autotest-20270102-021543-3ea074/../unrelated'):
        row = api('environment/prepare', dict(prepare(first, runtime), testProfile=value))
        assert not row['applied'] and not outside.exists() and contents(profiles) == before
    for key in ('runtimeDirectory', 'output', 'archiveDirectory', 'localDirectory', 'profilePath'):
        row = api('environment/prepare', dict(prepare(first, runtime), **{key: str(outside)}))
        assert not row['applied'] and not outside.exists() and contents(profiles) == before
    request = dict(prepare(first, runtime), sourceProfile=SUBSET, orderSha256=hashes, **options())
    target, lease = request['testProfile'], request['leaseId']
    answer = api('environment/prepare', request)
    assert answer['ready'], answer.get('error')
    proof = answer['evidence']
    config, saves = proof['configProtection'], proof['originalSaves']
    assert config['verified'] and config['protectionActive'] and config['files'] == 3
    assert config['bytes'] == sum(p.stat().st_size for p in protected)
    assert saves['verified'] and saves['physicalProbeAbsent'] and len(saves['sha256']) == 64
    roots = saves['roots']
    assert roots['source-profile']['files'] == 2 and roots['original-profile']['files'] == 1
    assert roots['documents-saves']['files'] == roots['documents-saves']['directories'] == 1
    assert roots['documents-mo2-alias']['state'] == 'absent' and not alias.exists()
    assert all(p.name not in json.dumps([config, saves]) for p in protected + original)
    for p in protected + original:
        locked(p)
    for p in ignored:
        p.write_bytes(b'not part of the protected set')
    assert api('environment')['ready']
    bound = dict(expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId'],
                 expectedProfile=target, checkProbe=1, leaseId=lease)
    query = 'environment?' + urlencode(bound)
    marker = owned(answer)['mapping']['marker']
    assert api(query)['marker'] == marker
    for k in bound:
        api('environment?' + urlencode({**bound, k: 'foreign'}), expected=400)
    for extra in ('&resources=1', '&checkProbe=1', '&leaseId=' + lease, '&sourceProfile=Original'):
        api(query + extra, expected=400)
    for extra in (protected[0].with_name('new.json'), game/'Saves/late.ess'):
        extra.write_bytes(b'foreign')
        blocked = api('environment')
        assert not blocked['ready'] and blocked['recoveryRequired']
        assert not {'originalSaves', 'configProtection'} & blocked['evidence'].keys()
        assert not api('test/authorize', body(first, target, lease))['ready']
        assert extra.read_bytes() == b'foreign'
        extra.unlink()
        assert api('environment')['ready']
    call = changed(first, target, lease, callerRunId=target[9:])
    assert api('test/dispatch', call)['ready']
    busy = root/'game/simulated-running'
    busy.touch()
    assert api(query)['physicalProbeAbsent']
    alias.mkdir()
    loose = alias/('Autotest_Map_' + marker + '.probe')
    loose.write_bytes(b'physical shadow')
    api(query, expected=400)
    assert loose.read_bytes() == b'physical shadow'
    loose.unlink()
    alias.rmdir()
    assert api(query)['physicalProbeAbsent']
    busy.unlink()
    confirm = dict(launchOperationId=call['operationId'], pairs=[])
    assert api('environment/checkpoint', changed(first, target, lease, **confirm))['ready']
    late = game/'Saves/newer.ess'
    late.write_bytes(b'preserve')
    failed = api('environment/restore', body(first, target, lease), 500)
    assert failed['recoveryRequired'] and (profiles/target).is_dir() and late.read_bytes() == b'preserve'
    locked(protected[0])
    late.unlink()
    returned = api('environment/restore', body(first, target, lease))
    assert returned['ready'] and returned['evidence']['configProtection'] == dict(config, protectionActive=False)
    assert returned['evidence']['originalSaves'] == saves and contents(profiles) == before
    api(query, expected=400)
    for p in protected + original:
        with p.open('r+b'):
            pass
    # With the same donor and original, the return proof contains three distinct roots.
    second = dict(body(first), runtime=runtime, testProfile=target, sourceProfile='Original', originalSaves=True)
    row = api('environment/prepare', second)
    assert row['ready'] and 'configProtection' not in row['evidence']
    assert 'original-profile' not in row['evidence']['originalSaves']['roots']
    assert 'physicalProbeAbsent' not in row['evidence']['originalSaves']
    assert api('environment/restore', body(first, target, second['leaseId']))['ready']
    fixture = dict(body(first), testProfile=target, sourceProfile=SUBSET, runtime=runtime, saveFixture=FIXTURE,
                   originalSaves=True, protectConfigs=True)
    result = api('environment/prepare', fixture)
    assert result['ready'], result.get('error')
    locked(original[1])
    assert api('environment/restore', body(first, target, fixture['leaseId']))['ready']
    assert contents(profiles) == before
    assert not list((root/'plugins').rglob('*.ess')) and not list(root.rglob('environment-results'))
    print(edition, 'donor providers, aggregate receipts, write locks, missing alias, live probe, return and recovery OK')
    if use_client:
        runtime_dir = root/'runtime/MO2ApIBridge'
        destination = 'SKSE/Plugins/devbench/config.json'
        output = root/'overwrite'/destination
        output.parent.mkdir(parents=True)
        output.write_bytes(b'{"alwaysActive":false}')
        entry = resource(runtime_dir/'active.json', 'DevBenchConfig', b'{"alwaysActive":true}', 'stagedPlugin',
                         destination=destination, beforeSha256=sha256(output.read_bytes()).hexdigest())
        register(runtime_dir/'environment-resources.json', entry)
        for plugin in options()['pluginOrder']['active']:
            (root/'mods/Основа'/plugin).write_bytes(b'inert VFS fixture')
        initial = contents(root)
        client(api, first, profiles, runtime, port, token, SUBSET, guards=options(),
               staging_only=True, order_sha256=hashes)
        assert contents(root) == initial
        output.unlink()
        config = root/'mods/Основа'/destination
        config.parent.mkdir()
        config.write_bytes(b'{"alwaysActive":true}')
        initial = contents(root)
        client(api, first, profiles, runtime, port, token, SUBSET, guards=options(), order_sha256=hashes)
        assert contents(root) == initial


if __name__ == '__main__':
    exe = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) > 2:
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
    for edition in ('se', 'vr'):
        with running(exe, edition) as (api, port, token, first, profiles):
            exercise(api, first, profiles, edition, port, token, len(sys.argv) > 2)

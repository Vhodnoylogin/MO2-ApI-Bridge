"""Run the actual environment planner. It never launches a game or a manager."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
import argparse
import configparser
import json
import os
import subprocess
import time


def inspect(exe, base, profile, game, runtime='se', *, managers=None, **options):
    payload = dict(base=str(base), profile=profile, game=str(game), runtime=runtime, managers=managers or {}, **options)
    result = subprocess.run([exe], input=json.dumps(payload).encode(), stdout=subprocess.PIPE,
                            check=True, timeout=60)
    return json.loads(result.stdout)


def offline(exe, base, game, edition):
    # Match the manager settings the native hook would read after passive
    # preparation, without changing ModOrganizer.ini or a running organizer.
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.read(base/'ModOrganizer.ini', encoding='utf-8-sig')
    settings = {k.partition('\\')[2]:v.strip('"') for k, v in ini['Plugins'].items() if k.startswith('rootbuilder\\')}
    for key in ('hash', 'backup', 'cache', 'migrated', 'redirect', 'autobuild'):
        settings[key] = settings.get(key) == 'true'
    if edition == 'se':
        settings.update(autobuild=False, redirect=False)
    before = time.monotonic()
    args = exe, base, 'Skyrim Autotest '+edition.upper(), game, 'se' if edition == 'se' else 'vr-virtual'
    package = inspect(*args, package=True)
    print('Source tree', package)
    result = inspect(*args, managers=dict(RootBuilder=True, settings=settings))
    assert 'error' not in result, result
    print(edition, round(time.monotonic()-before, 2), 's', result['rootBuilder']['mode'],
          result['loader']['sha256'], result['gameRoot'], result['rootBuilder'].get('winners'))
    return result


def fixtures(exe, root):
    profile = 'Test Ф'
    base, game = root/'organizer', root/'game'
    donor = base/'profiles'/profile
    mods, out, plugins = base/'mods', base/'overwrite', base/'plugins'
    for path in (donor, mods, out, plugins, game):
        path.mkdir(parents=True)
    (base/'ModOrganizer.exe').write_bytes(b'fixture')
    (game/'SkyrimSE.exe').write_bytes(b'se')
    loader = game/'skse64_loader.exe'
    loader.write_bytes(b'skse')
    menu = ('[customExecutables]\nsize=1\n1\\title=SKSE\n1\\binary=' + loader.as_posix() +
            '\n1\\workingDirectory=' + game.as_posix() + '\n')
    (base/'ModOrganizer.ini').write_text(menu, encoding='utf8')
    for path in ('modlist.txt', 'plugins.txt', 'loadorder.txt'):
        (donor/path).write_bytes(b'# notes\r\n')
    args = exe, base, profile, game
    ok = inspect(*args)
    assert 'error' not in ok, ok
    assert ok['rootBuilder']['mode'] == 'deployed' and ok['loader']['sha256'] == sha256(b'skse').hexdigest()
    # Registering the SKSE title cannot make a foreign image a trusted loader.
    # Only data files are seeded here, never a runnable launcher or game.
    (game/'SkyrimVR.exe').write_bytes(b'vr')
    (game/'openvr_api.dll').write_bytes(b'hardware')
    for runtime, filename in [('se','skse64_loader.exe'), ('vr-hardware','sksevr_loader.exe')]:
        allowed = game/filename
        for candidate in (allowed, game/'skse-tools.exe', game/'bridge-loader-probe.exe', base/filename):
            candidate.write_bytes(b'skse')
            (base/'ModOrganizer.ini').write_text(menu.replace(loader.as_posix(), candidate.as_posix()), encoding='utf8')
            result = inspect(*args, runtime)
            if candidate == allowed:
                assert 'error' not in result and Path(result['loader']['source']) == allowed
            else:
                assert 'Unexpected SKSE registration' in result.get('error',''), result
                candidate.unlink()
    print('SE and VR loader image paths checked, same title and same bytes elsewhere refused')
    (base/'ModOrganizer.ini').write_text(menu, encoding='utf8')
    assert 'error' in inspect(*args, source='../other')
    assert 'error' in inspect(*args, managers={'RootBuilder':True})
    assert 'error' in inspect(*args, managers={'RootDNA':True})
    assert 'error' in inspect(*args, managers={'FileWatchdog':True})
    (base/'ModOrganizer.ini').write_text(menu+'1\\arguments=unsafe\n', encoding='utf8')
    assert 'error' in inspect(*args)
    (base/'ModOrganizer.ini').write_text(menu, encoding='utf8')
    dna = plugins/'data/root_dna/profiles'/quote(profile, safe='')
    dna.mkdir(parents=True)
    definition = dict(schema_version=1, profile=profile, game_root=str(game), payloads=[])
    manifest = {**definition, 'links':[]}
    (dna/'rootdna_definition.json').write_text(json.dumps(definition))
    (dna/'rootdna_manifest.json').write_text(json.dumps(manifest))
    assert 'error' not in inspect(*args)
    lock = dna/'rootdna.lock'
    lock.touch()
    assert 'error' in inspect(*args)
    lock.unlink()
    definition['payloads'] = [dict(id='plugin', mod='Alpha', source='Root',
                                   links=[dict(source='a.dll', game='a.dll', kind='file')])]
    (dna/'rootdna_definition.json').write_text(json.dumps(definition))
    (donor/'modlist.txt').write_bytes(b'+Alpha\r\n')
    source, target = mods/'Alpha/Root/a.dll', game/'a.dll'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'declared')
    signature = sha256(f'rootdna-v1|plugin|file|{str(source).lower()}|{str(target).lower()}'.encode()).hexdigest()
    marker = dna/'markers'/(signature+'.json')
    marker.parent.mkdir()
    record = dict(source=str(source), target=str(target), signature=signature)
    marker.write_text(json.dumps(record))
    manifest['links'].append(dict(record, id='plugin', marker=str(marker), kind='file', link_mode='hardlink'))
    (dna/'rootdna_manifest.json').write_text(json.dumps(manifest))
    assert 'error' in inspect(*args)
    target.write_bytes(b'declared')
    assert 'error' in inspect(*args)  # same bytes do not establish hard-link ownership
    target.unlink()
    os.link(source, target)
    check = inspect(*args)
    assert check.get('rootDNA', {}).get('activeLinks') == 1, check
    # A matching root path does not authorize another game or a different
    # removal policy. An undeclared backup cannot just be ignored.
    manifest_file = dna/'rootdna_manifest.json'
    for item in (dict(manifest, game_identity=dict(root=str(game), name='Fallout4')),
                 dict(manifest, links=[dict(manifest['links'][0], return_to_game_on_remove=True)]),
                 dict(manifest, links=[dict(manifest['links'][0], backup=123)])):
        manifest_file.write_text(json.dumps(item))
        assert 'error' in inspect(*args)
    manifest_file.write_text(json.dumps(manifest))
    marker.write_text('{}')
    assert 'error' in inspect(*args)
    marker.write_text(json.dumps(record))
    other = dna.parent/'foreign'
    other.mkdir()
    foreign = other/'rootdna_manifest.json'
    foreign.write_text(json.dumps(dict(manifest, profile='foreign')))
    assert 'error' in inspect(*args)
    foreign.unlink()
    fw = plugins/'data/file_watchdog/profiles'/quote(profile, safe='')
    fw.mkdir(parents=True)
    managed = fw/'managed_routes.json'
    route = dict(version=7, game_identity={'root':str(game)}, routes=[])
    managed.write_text(json.dumps(route))
    assert 'error' not in inspect(*args)
    managed.write_text(json.dumps(dict(route, game_identity=dict(root=str(game), name='Skyrim VR'))))
    assert 'error' in inspect(*args)
    managed.write_text(json.dumps(route))
    lock = fw/'fw_operation.lock'
    lock.touch()
    assert 'error' in inspect(*args)
    lock.unlink()
    managed.write_text('{"version":6,"\\u0076ersion":7,'+json.dumps(route)[1:])
    assert 'error' in inspect(*args)
    route['routes'] = [dict(link=str(out/'ShaderCache'), target=str(mods/'FileWatchdog - Shaders'/'ShaderCache'),
                            ownership='fw-owned', profile='shader_cache', executables=[])]
    managed.write_text(json.dumps(route))
    assert 'error' in inspect(*args)
    (mods/'FileWatchdog - Shaders').mkdir()
    assert inspect(*args)['fileWatchdog']['outputs'] == 1
    route['routes'][0]['target'] = str(game/'ShaderCache')
    managed.write_text(json.dumps(route))
    assert 'error' in inspect(*args)
    assert source.read_bytes() == target.read_bytes() == b'declared' and source.samefile(target)
    print('Environment proof, deployment, identity, link ownership, Watchdog paths and locks OK')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('executable', type=Path)
    parser.add_argument('--instance', type=Path)
    parser.add_argument('--game', type=Path)
    parser.add_argument('--edition', choices=['se', 'vr'])
    args = parser.parse_args()
    exe = args.executable.resolve(strict=True)
    if args.instance:
        offline(exe, args.instance.resolve(strict=True), args.game.resolve(strict=True), args.edition)
    else:
        with TemporaryDirectory(dir=exe.parent) as where:
            fixtures(exe, Path(where))

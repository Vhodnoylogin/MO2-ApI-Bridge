"""Rehearse native environment checks against the three original plugin archives.

The isolated server reads plugin files as data. No plugin code is imported
and no live organizer, game root, mod or profile is passed to the server.
"""
from hashlib import sha256
from itertools import combinations
import json
import os
from pathlib import Path
from secrets import token_hex
import subprocess
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import SOURCE, body, contents, running

# Nexus file IDs 707262, 836534 and 860221. Do not silently accept another
# version of a plugin, even if the download name stays the same.
PACKAGES = {
    'rootbuilder': '902f1edf7ccae8fa625d4ea50b8fd36a0540cda121ad584989e4b1ed977046b1',
    'root_dna': '8752109e479b7b61cf316e4a38f98d884552d1fb5ae736da41143ab52e1bc914',
    'file_watchdog': '94ab6f459768cf7d62294d663d84a42ecbda4bbb8302347f6e63e46255358535',
}
VERSIONS = {'root_dna': '2.0.0', 'file_watchdog': '4.3.1'}


def populate(root, selected, archives, seven):
    plugins = root/'plugins'
    for name in selected:
        archive = archives[name]
        assert archive.is_file() and sha256(archive.read_bytes()).hexdigest() == PACKAGES[name], name
        destination = plugins
        if name == 'rootbuilder':
            (plugins/'data/RootBuilder').mkdir(parents=True)
        else:
            destination /= name
            destination.mkdir()
        subprocess.run([seven, 'x', '-bso0', '-aos', archive], cwd=destination, check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
        assert (plugins/name/'__init__.py').is_file()


def local(path):
    # An encoded Cyrillic profile plus a 64-digit marker can exceed MAX_PATH.
    # Keep the manifest values in the original Windows spelling.
    return Path('\\\\?\\' + str(path))


def write(path, data):
    path = local(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


def dna(root, identity, edition):
    game = root/'game'
    folder = root/'plugins/data/root_dna/profiles'/quote(SOURCE, safe='')
    game_exe = 'SkyrimSE.exe' if edition == 'se' else 'SkyrimVR.exe'
    (game/'Data').mkdir()
    stock = root/'mods/Clean'
    (stock/'Data').mkdir(parents=True)
    (stock/game_exe).write_bytes((game/game_exe).read_bytes())
    payload = root/'mods/Payload/files'
    payload.mkdir(parents=True)
    source = payload/'check.dat'
    target = game/'check.dat'
    source.write_bytes(b'sample content')
    os.link(source, target)
    spec = dict(schema_version=1, profile=SOURCE, game_root=str(game), game_identity=identity)
    plan = dict(id='check', mod='Payload', source='files', follow_mod_state=False,
                links=[dict(kind='file', source=source.name, game=target.name)])
    definition = dict(spec, payloads=[plan], stock_game=dict(mod='Clean', source='.', game=game_exe))
    write(folder/'rootdna_definition.json', definition)
    signature = sha256(f'rootdna-v1|check|file|{str(source).lower()}|{str(target).lower()}'.encode()).hexdigest()
    marker = folder/'markers'/(signature + '.json')
    data = dict(signature=signature, source=str(source), target=str(target))
    write(marker, data)
    backup = folder/'backups/backups/previous'/target.name
    local(backup).parent.mkdir(parents=True)
    local(backup).write_bytes(b'original')
    record = dict(data, id='check', kind='file', link_mode='hardlink', backup=str(backup),
                  marker=str(marker), return_to_game_on_remove=False)
    write(folder/'rootdna_manifest.json', dict(spec, links=[record]))
    return stock/game_exe, folder, backup


def watchdog(root, identity):
    folder = root/'plugins/data/file_watchdog/profiles'/quote(SOURCE, safe='')
    mod = 'FileWatchdog - Runtime Staging Output - ' + SOURCE
    target = root/'mods'/mod/'SKSE'
    target.mkdir(parents=True)
    settings = root/'profiles'/SOURCE/'settings.ini'
    settings.write_text(f'[custom_overwrites]\nSKSE={mod}\nStart%20the%20Mayhem%21={mod}\n', encoding='utf-8')
    item = dict(profile='skse_runtime', ownership='fw-owned', link=str(root/'overwrite/SKSE'),
                target=str(target), executables=['SKSE', 'Start the Mayhem!'])
    write(folder/'managed_routes.json', dict(version=7, game_identity=identity, routes=[item]))
    return folder


def lifecycle(exe, edition, selected, archives, seven):
    with running(exe, edition) as (api, _, _, first, profiles):
        root = profiles.parent
        populate(root, selected, archives, seven)
        identity = dict(name='SkyrimSE' if edition == 'se' else 'Skyrim VR', root=str(root/'game').lower())
        if 'root_dna' in selected:
            stock, manifest, backup = dna(root, identity, edition)
        if 'file_watchdog' in selected:
            routes = watchdog(root, identity)
        runtime = 'se' if edition == 'se' else 'vr-hardware'
        test = 'Autotest-20261231-201729-' + token_hex(3)

        def request():
            return dict(body(first), testProfile=test, sourceProfile=SOURCE, runtime=runtime)

        def denied(**options):
            refused = api('environment/prepare', dict(request(), **options))
            assert not refused['ready'] and not refused['applied'] and not refused['recoveryRequired'], refused
            assert not (profiles/test).exists()
            return refused['error']

        if 'file_watchdog' in selected:
            # Failure must precede registry resolution and profile creation.
            pin = dict(resourceId='unknown', sha256='0'*64, destination='SKSE/Plugins/Example.dll')
            assert 'File Watchdog owns Overwrite' in denied(stagedPlugins=[pin])
            assert not list((root/'overwrite').iterdir())
        audit_root = local(root)
        before = contents(audit_root)
        prepare = request()
        lease = prepare['leaseId']
        ready = api('environment/prepare', prepare)
        assert ready.get('ready'), (selected, ready.get('error'))
        evidence = ready['evidence']
        assert ('pluginTreeSha256' in evidence['rootBuilder']) == ('rootbuilder' in selected)
        for name, key in (('root_dna', 'rootDNA'), ('file_watchdog', 'fileWatchdog')):
            info = evidence[key]
            assert info['enabled'] == (name in selected)
            if name not in selected:
                assert 'implementation' not in info
                continue
            pin = info['implementation']
            assert pin['declaredVersion'] == VERSIONS[name]
            files = pin['sha256']
            assert '__init__.py' in files
            assert all(sha256((root/'plugins'/name/file).read_bytes()).hexdigest() == digest
                       for file, digest in files.items())
        if 'root_dna' in selected:
            assert evidence['rootDNA']['activeLinks'] == 1
            assert evidence['rootDNA']['stockGame']['sameBytes']
        if 'file_watchdog' in selected:
            assert evidence['fileWatchdog']['outputs'] == 1
            assert evidence['fileWatchdog']['routing'] == 'isolated-overwrite'
            assert b'FileWatchdog' not in (profiles/test/'settings.ini').read_bytes()
            other = routes.parent/'Other'
            other.mkdir()
            lock = other/'fw_operation.lock'
            lock.touch()
            assert not api('environment')['ready']
            assert not api('test/authorize', body(first, test, lease))['ready']
            lock.unlink()
            other.rmdir()
        assert api('test/authorize', body(first, test, lease))['ready']
        assert api('environment/restore', body(first, test, lease))['ready']
        assert before == contents(audit_root)
        # Run each negative case on the standalone package only.
        if selected == ('root_dna',):
            stock.write_bytes(b'wrong size')
            assert 'stock game size' in denied()
            stock.write_bytes(b'inert')
            path = manifest/'rootdna_manifest.json'
            original = json.loads(local(path).read_text(encoding='utf-8'))
            for extra in (dict(return_to_game_on_remove=True), dict(backup=False),
                          dict(backup=str(manifest.parent/'foreign.dat'))):
                write(path, dict(original, links=[dict(original['links'][0], **extra)]))
                denied()
            write(path, dict(original, game_identity=dict(identity, name='Fallout4')))
            assert 'Wrong managed game' in denied()
            write(path, original)
            local(backup).unlink()
            denied()
            local(backup).write_bytes(b'original')
        if selected == ('file_watchdog',):
            first_row = request()
            assert api('environment/prepare', first_row)['ready']
            unexpected = root/'overwrite/unattributed.log'
            unexpected.write_bytes(b'not ours')
            blocked = api('environment/restore', body(first, test, first_row['leaseId']), 500)
            assert blocked['recoveryRequired'] and unexpected.read_bytes() == b'not ours'
            unexpected.unlink()
            assert api('environment/restore', body(first, test, first_row['leaseId']))['ready']
            assert before == contents(audit_root)
        if len(selected) == 1:
            code = root/'plugins'/selected[0]/'__init__.py'
            code.write_bytes(code.read_bytes() + b'\n# synthetic change\n')
            refusal = denied()
            assert ('not the verified 5.1.1' if selected[0] == 'rootbuilder' else
                    'Unverified manager implementation') in refusal, refusal
        print(edition, '+'.join(selected), 'OK', flush=True)


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) != 6:
        raise SystemExit('Expected environment_server.exe, 7z.exe, Root Builder ZIP, RootDNA 7z, File Watchdog 7z')
    exe, seven, *files = (Path(p).resolve(strict=True) for p in sys.argv[1:])
    assert seven.name.lower() == '7z.exe' and exe.name.lower() == 'environment_server.exe'
    packages = dict(zip(PACKAGES, files, strict=True))
    for mode in ('se', 'vr'):
        for n in range(1, 4):
            for chosen in combinations(PACKAGES, n):
                lifecycle(exe, mode, chosen, packages, seven)

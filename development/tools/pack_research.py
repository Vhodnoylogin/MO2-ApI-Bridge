"""Package the optional Windows x64 Research worker for the Bridge API."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack import (ROOT, SOURCE_ROOT, documents, find_package, plugin_id_and_version,
                  source_bytes, text, write_7z)

CLIENT = Path(SOURCE_ROOT, 'mo2aibridge_research')
FOLDER = 'mo2aibridge/research'
SOURCES = ('__init__', 'worker', 'saved_profiles', 'profile_layers', 'observe', 'downloads',
           'generator_inputs', 'generator_behaviors', 'generator_builds')
PIN = json.loads(source_bytes(Path(__file__).resolve().with_name('readers.lock.json')))
COMPATIBILITY = ('__init__', 'archives', 'assets', 'binary', 'check', 'configuration', 'declarations', 'generation',
                 'interfaces', 'links', 'members', 'meshes', 'packages', 'records', 'rules', 'vmad')


def shared_readers(repo):
    """Read verified Git blobs without running upstream code or following its checkout."""
    revision = PIN['revision']
    hashes = PIN['sha256']
    if (not re.fullmatch('[a-f0-9]{40}', revision)
            or hashes.keys() != {'bridge_vfs.py', 'mo2_profile.py', 'pex_format.py'}):
        raise ValueError('Invalid shared reader pin')

    def read(path):
        return subprocess.check_output(
            ['git', '--no-optional-locks', '--no-replace-objects', '-C', str(repo),
             'show', revision + ':' + path], env=dict(os.environ, GIT_NO_LAZY_FETCH='1'))

    if read('LICENSE').replace(b'\r\n', b'\n') != text(Path(ROOT, 'LICENSE')):
        raise ValueError('Review the Autotest license before redistributing')
    source = PIN['directory'] + '/'
    version = re.search(rb'^__version__ = "([0-9A-Za-z.+-]+)"$', read(source + '__init__.py'), re.M)
    if not version or 'v' + version[1].decode('ascii') != PIN['tag']:
        raise ValueError('Unexpected shared reader version')
    files = {'mo2_readers/__init__.py': version[0] + b'\n'}
    for name, expected in hashes.items():
        data = read(source + name)
        if sha256(data).hexdigest() != expected:
            raise ValueError('Unexpected reader content: ' + name)
        files['mo2_readers/' + name] = data
    return files


def payload(autotest):
    files = {}
    for folder, names in ((CLIENT, SOURCES), (CLIENT / 'compatibility', COMPATIBILITY)):
        for name in names:
            path = folder / (name + '.py')
            files[path.relative_to(SOURCE_ROOT).as_posix()] = text(path)
    version = re.search(rb"^__version__ = '(\d+\.\d+\.\d+)'$", files[CLIENT.name + '/__init__.py'], re.M)
    if not version:
        raise ValueError('Missing Research worker version')
    version = version[1].decode('ascii')
    if plugin_id_and_version(find_package()) != (FOLDER.split('/')[0], version):
        raise ValueError('The Research extension and MO2 plugin must have matching versions')
    files.update(documents('research'))
    files.update(shared_readers(autotest))
    manifest = dict(extension='research', protocolVersion=2, version=version, target='windows-x64',
                    requiresPython='CPython >=3.11 x64',
                    sharedReaders=dict(source=PIN['source'], tag=PIN['tag'],
                                       revision=PIN['revision'], license='LICENSE'),
                    sha256={k: sha256(value).hexdigest() for k, value in sorted(files.items())})
    files['manifest.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    return version, files


def build(output, autotest, seven):
    version, files = payload(autotest)
    output.mkdir(parents=True, exist_ok=True)
    name = f'mo2aibridge-research-{version}-windows-x64.7z'
    return write_7z(output, name, FOLDER, files, seven)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--autotest-repo', required=True, type=Path, help='Skyrim Autotest Git repository')
    parser.add_argument('--seven-zip', default='7z', help='7z executable')
    parser.add_argument('--output', type=Path, default=Path(ROOT, 'target', 'release'))
    args = parser.parse_args()
    path = build(args.output, args.autotest_repo, args.seven_zip)
    print(sha256(path.read_bytes()).hexdigest(), path)

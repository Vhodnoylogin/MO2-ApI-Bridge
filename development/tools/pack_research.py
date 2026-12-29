"""Package the optional Windows x64 Research worker for the Bridge API."""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack import ROOT, SOURCE_ROOT, find_package, plugin_id_and_version, source_bytes, write_7z

CLIENT = Path(SOURCE_ROOT, 'mo2aibridge_research')
FOLDER = 'mo2aibridge/research'
SOURCES = ('__init__', 'worker', 'saved_profiles', 'profile_layers', 'observe', 'downloads',
           'generator_inputs', 'generator_behaviors', 'generator_builds')
PYTHON = 'python-3.14.11-embed-amd64.zip'
PYTHON_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
READERS_REVISION = 'c81d4cba4b180825926b0aa155ae7faa3c08fd25'
READERS = ('bridge_vfs', 'mo2_profile', 'pex_format')
COMPATIBILITY = ('__init__', 'archives', 'assets', 'check', 'configuration', 'declarations', 'generation',
                 'interfaces', 'links', 'members', 'meshes', 'packages', 'records', 'rules', 'vmad')


def python_files(archive):
    data = archive.read_bytes()
    if sha256(data).hexdigest() != PYTHON_SHA256:
        raise ValueError('Expected the original ' + PYTHON)
    with ZipFile(io.BytesIO(data)) as z:
        return {'python/' + name: z.read(name) for name in z.namelist()}


def shared_readers(repo):
    """Use the same three standalone readers as Autotest, without its runtime or import hooks."""
    def read(path):
        return subprocess.check_output(
            ['git', '--no-optional-locks', '--no-replace-objects', '-C', str(repo),
             'show', READERS_REVISION + ':' + path], env=dict(os.environ, GIT_NO_LAZY_FETCH='1'))

    # Both projects use the same copyright notice and MIT text.
    if read('LICENSE').replace(b'\r\n', b'\n') != text(Path(ROOT, 'LICENSE')):
        raise ValueError('Review the Autotest license before redistributing')
    source = 'development/common/src/main/skyrim_autotest'
    # Preserve saved/1's autotestVersion field without executing the upstream initializer.
    version = re.search(rb'^__version__ = "([0-9A-Za-z.+-]+)"$', read(source + '/__init__.py'), re.M)
    if not version:
        raise ValueError('Missing shared reader version')
    files = {f'mo2_readers/{name}.py': read(f'{source}/{name}.py') for name in READERS}
    files['mo2_readers/__init__.py'] = version[0] + b'\n'
    return files


def text(path):
    return source_bytes(path).replace(b'\r\n', b'\n')


def payload(archive, autotest):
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
    files['LICENSE'] = text(Path(ROOT, 'LICENSE'))
    for name in ('README.md', 'README.ru.md'):
        guide = text(Path(ROOT, 'development', 'docs', 'research', name))
        files[name] = guide.replace(b'](../../src/main/plugin_mo2aibridge/API.md', b'](../API.md')
    files.update(python_files(archive))
    files.update(shared_readers(autotest))
    manifest = dict(extension='research', protocolVersion=2, version=version, target='windows-x64',
                    python=dict(archive=PYTHON, sha256=PYTHON_SHA256, license='python/LICENSE.txt'),
                    sharedReaders=dict(source='https://github.com/Vhodnoylogin/skyrim-autotest',
                                       revision=READERS_REVISION, license='LICENSE'),
                    sha256={k: sha256(value).hexdigest() for k, value in sorted(files.items())})
    files['manifest.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    return version, files


def build(output, archive, autotest, seven):
    version, files = payload(archive, autotest)
    output.mkdir(parents=True, exist_ok=True)
    name = f'mo2aibridge-research-{version}-windows-x64.7z'
    return write_7z(output, name, FOLDER, files, seven)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--autotest-repo', required=True, type=Path, help='Skyrim Autotest Git repository')
    parser.add_argument('--python-zip', required=True, type=Path, help=PYTHON)
    parser.add_argument('--seven-zip', default='7z', help='7z executable')
    parser.add_argument('--output', type=Path, default=Path(ROOT, 'target', 'release'))
    args = parser.parse_args()
    path = build(args.output, args.python_zip, args.autotest_repo, args.seven_zip)
    print(sha256(path.read_bytes()).hexdigest(), path)

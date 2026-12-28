"""Package the optional Windows x64 Bridge Research extension and its offline CLI."""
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
SOURCES = ('__init__', '__main__', 'worker', 'saved_profiles', 'profile_layers', 'observe',
           'generator_inputs', 'generator_behaviors', 'generator_builds')
PYTHON = 'python-3.14.11-embed-amd64.zip'
PYTHON_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
AUTOTEST = 'a80dcea38c0a0fd6facfc6f3b8b8d1bd9b4b40e1'
SUPPORT = ('__init__', 'bridge_vfs', 'command_bus', 'component_selection', 'config',
           'connection', 'copied_profile', 'devbench_startup', 'editions', 'profile_cache',
           'profile_inputs', 'root_builder', 'session_guard', 'setup', 'storage')


def python_files(archive):
    data = archive.read_bytes()
    if sha256(data).hexdigest() != PYTHON_SHA256:
        raise ValueError('Expected the original ' + PYTHON)
    with ZipFile(io.BytesIO(data)) as z:
        return {'python/' + name: z.read(name) for name in z.namelist()}


def autotest_files(repo):
    """Only the reader's dependencies, from a public revision, never the working tree."""
    def read(path):
        return subprocess.check_output(
            ['git', '--no-optional-locks', '--no-replace-objects', '-C', str(repo),
             'show', AUTOTEST + ':' + path], env=dict(os.environ, GIT_NO_LAZY_FETCH='1'))

    files = {'skyrim_autotest/' + name + '.py':
             read('development/common/src/main/skyrim_autotest/' + name + '.py')
             for name in SUPPORT}
    # Both projects use the same copyright notice and MIT text.
    if read('LICENSE').replace(b'\r\n', b'\n') != text(Path(ROOT, 'LICENSE')):
        raise ValueError('Review the Autotest license before redistributing')
    return files


def text(path):
    return source_bytes(path).replace(b'\r\n', b'\n')


def payload(archive, autotest):
    files = {CLIENT.name + '/' + name + '.py': text(CLIENT / (name + '.py')) for name in SOURCES}
    version = re.search(rb"^__version__ = '(\d+\.\d+\.\d+)'$", files[CLIENT.name + '/__init__.py'], re.M)
    if not version:
        raise ValueError('Missing research client version')
    version = version[1].decode('ascii')
    if plugin_id_and_version(find_package()) != (FOLDER.split('/')[0], version):
        raise ValueError('The Research extension and MO2 plugin must have matching versions')
    files['Research.cmd'] = text(CLIENT / 'Research.cmd').replace(b'\n', b'\r\n')
    files['LICENSE'] = text(Path(ROOT, 'LICENSE'))
    for name in ('README.md', 'README.ru.md'):
        files[name] = text(Path(ROOT, 'development', 'docs', 'research', name))
    files.update(python_files(archive))
    files.update(autotest_files(autotest))
    manifest = dict(extension='research', protocolVersion=1, version=version,
                    target='windows-x64', launcher='Research.cmd',
                    python=dict(archive=PYTHON, sha256=PYTHON_SHA256, license='python/LICENSE.txt'),
                    autotest=dict(source='https://github.com/Vhodnoylogin/skyrim-autotest',
                                  revision=AUTOTEST, license='LICENSE'),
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

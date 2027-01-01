"""Build identity from the exact packaged files to the offline /session route."""

from contextlib import redirect_stdout
from hashlib import sha256
from importlib import import_module
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import common
import fake_mo2

fake_mo2.install()
sys.path.insert(0, common.TOOLS)
import pack
import pack_research


class PackagedBuildTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = fake_mo2.Fixture()
        self.addCleanup(self.fixture.cleanup)

    def build(self, output, source):
        output.mkdir(exist_ok=True)
        with (patch.object(pack, 'find_package', return_value=str(source)),
              redirect_stdout(io.StringIO())):
            pack.main(str(output))
        (archive,) = output.glob('*.zip')
        return archive

    def pack(self, output, source):
        archive = self.build(output, source)
        extract_to = output / 'extracted'
        with ZipFile(archive) as files:
            self.assertIsNone(files.testzip())
            files.extractall(extract_to)
            package_name = files.namelist()[0].split('/', 1)[0]
            pairs = []
            for name in sorted(files.namelist()):
                relative = name.split('/', 1)[1]
                if relative != '_build.py':
                    pairs.append([relative, sha256(files.read(name)).hexdigest()])
        manifest = json.dumps(pairs, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        return extract_to / package_name, sha256(manifest).hexdigest()

    def session(self, package):
        services = import_module(package + '.services')
        svc = services.Services(self.fixture.organizer, lambda fn, **kwargs: fn(), '')
        get, _, _ = svc.routes()
        self.assertEqual(get['/help']({})['markdown'],
                         (Path(common.PKG) / 'API.md').read_text(encoding='utf-8'))
        self.assertEqual(get['/help']({'topic': ['api']}), get['/help']({}))
        self.assertEqual(get['/help']({'topic': ['agents']})['markdown'],
                         (Path(common.PKG) / 'AGENTS.md').read_text(encoding='utf-8'))
        for invalid in ({'topic': ['other']}, {'topic': ['agents', 'api']}, {'path': ['../LICENSE']}):
            with self.assertRaises(ValueError):
                get['/help'](invalid)
        session = get['/session']()
        self.assertEqual(session['capabilities']['agentHelp'], '/help?topic=agents')
        return session

    def copy_source(self):
        source = self.root / 'source'
        shutil.copytree(common.PKG, source, ignore=shutil.ignore_patterns('__pycache__'))
        return source

    def test_research_reader_pin_requires_all_three_exact_blobs(self):
        pin = pack_research.PIN
        readers = {name: name.encode() for name in pin['sha256']}
        hashes = {name: sha256(data).hexdigest() for name, data in readers.items()}
        prefix = pin['directory'] + '/'
        upstream = {prefix + k: v for k, v in readers.items()}
        upstream['LICENSE'] = pack.text(Path(pack.ROOT, 'LICENSE'))
        version = ('__version__ = "' + pin['tag'][1:] + '"\n').encode()
        upstream[prefix + '__init__.py'] = version + b'raise RuntimeError("not for distribution")\n'

        def read(args, *, env):
            self.assertIn('--no-replace-objects', args)
            self.assertEqual(env.get('GIT_NO_LAZY_FETCH'), '1')
            revision, path = args[-1].split(':', 1)
            self.assertEqual(revision, pin['revision'])
            return upstream[path]

        with patch.dict(pin, sha256=hashes), patch.object(pack_research.subprocess, 'check_output', read):
            files = pack_research.shared_readers('unused')
            self.assertEqual(files.pop('mo2_readers/__init__.py'), version)
            self.assertEqual(files, {'mo2_readers/' + k: v for k, v in readers.items()})
            for path in upstream:
                with self.subTest(path=path), patch.dict(upstream, {path: b'changed'}), \
                        self.assertRaises(ValueError):
                    pack_research.shared_readers('unused')
            with patch.dict(hashes, {'extra.py': '0' * 64}), self.assertRaises(ValueError):
                pack_research.shared_readers('unused')

    def test_documentation_comes_from_the_guides_and_repository_license(self):
        self.assertEqual(Path(pack.find_package()), Path(common.PKG))
        source = self.copy_source()
        (source / 'research').mkdir(exist_ok=True)
        (source / 'research' / 'worker.py').write_text('private', encoding='utf-8')
        for name in ('LICENSE', 'README.md', 'README.ru.md'):
            self.assertFalse((source / name).exists())
            (source / name).write_text('Local file, do not distribute', encoding='utf-8')
        package, _ = self.pack(self.root / 'out', source)
        license_text = (Path(pack.ROOT) / 'LICENSE').read_bytes().replace(b'\r\n', b'\n')
        self.assertEqual((package / 'LICENSE').read_bytes(), license_text)
        for name in ('README.md', 'README.ru.md'):
            text = (package / name).read_text(encoding='utf-8')
            self.assertIn('](API.md)', text)
            self.assertIn('](AGENTS.md)', text)
            self.assertIn('](LICENSE)', text)
            self.assertNotIn('../', text)
        self.assertFalse((package / 'mo2aibridge_research').exists())
        self.assertFalse((package / 'research').exists())

    def test_reproducible_zip_does_not_modify_a_preexisting_package_directory(self):
        source = self.copy_source()
        output = self.root / 'output'
        existing_package = output / common.PLUGIN_ID
        existing_package.mkdir(parents=True)
        marker = existing_package / 'local-state.txt'
        marker.write_bytes(b'previous package')
        archive = self.build(output, source)
        initial = archive.read_bytes()
        init = source / '__init__.py'
        init.write_bytes(init.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
        os.utime(init, (1700000000, 1700000000))
        self.assertEqual(sha256(self.build(output, source).read_bytes()).digest(),
                         sha256(initial).digest())
        self.assertEqual(marker.read_bytes(), b'previous package')
        self.assertEqual(list(existing_package.iterdir()), [marker])

    def test_only_locale_section_files_are_packaged(self):
        source = self.copy_source()
        language = source / 'locale' / 'en'
        (language / 'extra.JSON').write_text('{"test.label":"test string"}', encoding='utf-8')
        (language / 'local-token.txt').write_bytes(b'synthetic local value')
        (language / (common.PLUGIN_ID + '-config.json')).write_bytes(b'{}')
        (language / 'cached.pyc').write_bytes(b'synthetic bytecode')
        nested = language / 'nested'
        nested.mkdir()
        (nested / 'private.json').write_bytes(b'{}')
        (source / 'locale' / 'top-level.json').write_bytes(b'{}')
        archive = self.build(self.root / 'output', source)
        with ZipFile(archive) as files:
            names = set(files.namelist())
        root = common.PLUGIN_ID + '/locale/'
        self.assertIn(root + 'en/extra.JSON', names)
        excluded = ('en/local-token.txt', 'en/' + common.PLUGIN_ID + '-config.json',
                    'en/cached.pyc', 'en/nested/private.json', 'top-level.json')
        self.assertEqual({root + name for name in excluded} & names, set())

    def test_linked_locale_folder_is_rejected(self):
        source = self.copy_source()
        external = self.root / 'external'
        external.mkdir()
        (external / 'private.json').write_bytes(b'{}')
        link = source / 'locale' / 'linked'
        if os.name == 'nt':
            from _winapi import CreateJunction
            CreateJunction(str(external), str(link))
        else:
            link.symlink_to(external, target_is_directory=True)
        with self.assertRaisesRegex(SystemExit, 'linked package entry'):
            self.build(self.root / 'output', source)

    def test_failed_zip_write_preserves_previous_archive(self):
        source = self.copy_source()
        output = self.root / 'output'
        archive = self.build(output, source)
        initial = archive.read_bytes()
        with (patch.object(ZipFile, 'open', side_effect=OSError('synthetic write failure')),
              self.assertRaises(OSError)):
            self.build(output, source)
        self.assertEqual(archive.read_bytes(), initial)
        self.assertEqual(list(output.iterdir()), [archive])

    def test_direct_source_reports_unknown(self):
        self.assertIsNone(self.session(common.NAME)['bridgeBuildSha256'])

    def test_packages_of_same_version_and_identity_lifetime(self):
        first, first_hash = self.pack(self.root / 'first', Path(common.PKG))
        second_source = self.root / 'source'
        shutil.copytree(first, second_source, ignore=shutil.ignore_patterns('_build.py'))
        with (second_source / 'services.py').open('ab') as file:
            file.write(b'\n# Different payload, same version.\n')
        second, second_hash = self.pack(self.root / 'second', second_source)
        second_loaded = second.with_name('other_bridge')
        second.rename(second_loaded)
        with patch.object(sys, 'path', [str(first.parent), str(second_loaded.parent), *sys.path]):
            loaded = self.session(first.name)
            self.assertEqual(loaded['bridgeBuildSha256'], first_hash)
            shutil.copyfile(second_loaded / '_build.py', first / '_build.py')
            shutil.copyfile(second_loaded / 'services.py', first / 'services.py')
            restarted = self.session(first.name)
            self.assertNotEqual(restarted['serverBootId'], loaded['serverBootId'])
            self.assertEqual(restarted['bridgeBuildSha256'], first_hash)
            fresh = self.session(second_loaded.name)
            self.assertEqual(fresh['bridgeVersion'], loaded['bridgeVersion'])
            self.assertEqual(fresh['bridgeBuildSha256'], second_hash)
            self.assertNotEqual(second_hash, first_hash)


if __name__ == '__main__':
    unittest.main()

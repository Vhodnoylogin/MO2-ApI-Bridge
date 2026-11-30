"""Build identity from the exact packaged files to the offline /session route."""

from contextlib import redirect_stdout
from hashlib import sha256
from importlib import import_module
import io
import json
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
sys.path.insert(0, common.SOURCE_ROOT)
import pack


class PackagedBuildTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = fake_mo2.Fixture()
        self.addCleanup(self.fixture.cleanup)

    def pack(self, output, source):
        output.mkdir()
        with (patch.object(pack, 'find_package', return_value=str(source)),
              redirect_stdout(io.StringIO())):
            pack.main(str(output))
        (archive,) = output.glob('*.zip')
        with ZipFile(archive) as files:
            package_name = files.namelist()[0].split('/', 1)[0]
            pairs = []
            for name in sorted(files.namelist()):
                relative = name.split('/', 1)[1]
                if relative != '_build.py':
                    pairs.append([relative, sha256(files.read(name)).hexdigest()])
        manifest = json.dumps(pairs, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        return output / package_name, sha256(manifest).hexdigest()

    def session(self, package):
        services = import_module(package + '.services')
        routes = import_module(package + '.routes')
        svc = services.Services(self.fixture.organizer, lambda fn, **kwargs: fn(), '')
        get, _ = routes.build(svc)
        return get['/session']()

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

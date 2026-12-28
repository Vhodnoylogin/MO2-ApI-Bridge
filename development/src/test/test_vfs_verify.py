"""VFS verification with fake native state and real disposable backing files."""
import csv
import hashlib
import importlib
import os
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import fake_mo2

fake_mo2.install()
import common

service_module = importlib.import_module(common.NAME + '.services')
config = importlib.import_module(common.NAME + '.config')
operations = importlib.import_module(common.NAME + '.operations')
vfsverify = importlib.import_module(common.NAME + '.vfsverify')


class VfsVerification(unittest.TestCase):
    def setUp(self):
        self.fx = fake_mo2.Fixture()
        self.addCleanup(self.fx.cleanup)
        self.o = self.fx.organizer
        self.qt_calls = 0
        self.in_qt = False
        self.path = 'meshes/shared.nif'
        self.real = Path(self.o.resolvePath(self.path))
        self.reset_service()

    def reset_service(self, **limits):
        self.svc = service_module.Services(self.o, self.run_main, 'README.md',
                                           cfg=config.Config(limits))
        self.reader = self.svc.reader

    def run_main(self, fn, timeout=None):
        self.qt_calls += 1
        self.assertFalse(self.in_qt)
        self.in_qt = True
        try:
            return fn()
        finally:
            self.in_qt = False

    def verify(self, *paths, **expected):
        return self.reader.vfs_verify({'paths': list(paths), **expected})

    def analyze(self, *paths, name='Alpha Mod', **extra):
        return self.svc.analyze_paths(dict(name=name, paths=list(paths), **extra))

    def test_analysis_preserves_duplicates_and_native_priority(self):
        with patch('os.walk', side_effect=AssertionError('inventory walk')), \
                patch.object(self.o, 'getFileOrigins', wraps=self.o.getFileOrigins) as lookup:
            result = self.analyze(self.path, 'nothing', r'meshes\shared.nif')
        self.assertTrue(result['complete'])
        self.assertEqual(lookup.call_count, 2)
        self.assertEqual(len(result['files']), 3)
        first, absent, repeated = result['files']
        self.assertEqual(first, repeated)
        self.assertEqual(first['winner'], 'Beta Mod')
        self.assertEqual(first['origins'], ['Beta Mod', 'Alpha Mod'])
        self.assertTrue(first['looseMember'])
        self.assertTrue(first['provider'])
        self.assertEqual(absent, dict(path='nothing', winner=None, origins=[],
                                      provider=False, looseMember=False, status='ok'))

    def test_inactive_file_is_independent_of_visible_providers(self):
        row = self.analyze(self.path, name='Delta Mod')['files'][0]
        self.assertTrue(row['looseMember'])
        self.assertFalse(row['provider'])
        self.assertEqual(row['winner'], 'Beta Mod')

    def test_empty_origins_are_known_for_unicode_loose_member(self):
        path = 'textures/снег.dds'
        Path(self.fx.path('mods', 'Alpha Mod', path)).write_bytes(b'')
        row = self.analyze(path)['files'][0]
        self.assertTrue(row['looseMember'])
        self.assertEqual(row['origins'], [])
        self.assertEqual(row['status'], 'ok')

    def test_invalid_analysis_paths_never_reach_qt(self):
        self.reset_service(vfsVerifyPathLimit=2)
        for args in [(), ('a', 'b', 'c'), ('../a',), ('C:bad',), (r'\\host\x',),
                     ('a/../b',), ('a:stream',), ('NUL',), ('я'*513,), ('a.',), (None,)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.analyze(*args)
        self.assertEqual(self.qt_calls, 0)

    def test_expected_identity_is_checked_before_origins(self):
        with patch.object(self.o, 'getFileOrigins') as lookup:
            for body in [dict(expectedProfile='Other'), dict(expectedInstance='wrong'),
                         dict(expectedServerBootId='wrong'), dict(name='Missing')]:
                with self.subTest(body=body), self.assertRaises(ValueError):
                    self.analyze(self.path, **body)
            lookup.assert_not_called()

    def test_analysis_failure_does_not_invent_negative_evidence(self):
        with patch.object(self.o, 'getFileOrigins', side_effect=[PermissionError(), []]):
            result = self.analyze(self.path, 'gone')
        self.assertFalse(result['complete'])
        row, other = result['files']
        self.assertIsNone(row['origins'])
        self.assertIsNone(row['provider'])
        self.assertTrue(row['looseMember'])
        self.assertEqual(other['status'], 'ok')

    def test_disk_errors_do_not_deny_membership(self):
        with patch.object(vfsverify, 'loose_member', return_value=None):
            result = self.analyze(self.path)
        self.assertFalse(result['complete'])
        self.assertIsNone(result['files'][0]['looseMember'])
        self.assertTrue(result['files'][0]['provider'])

    def test_reparse_point_stops_disk_probe(self):
        import stat
        link = SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                               st_mode=stat.S_IFDIR)
        root = self.fx.root
        with patch('os.lstat', side_effect=[os.stat(root), link, os.stat(__file__)]) as probe:
            self.assertIsNone(vfsverify.loose_member(root, 'meshes/x.nif'))
        self.assertEqual(probe.call_count, 2)

    def test_drift_invalidates_whole_batch(self):
        def drift(_):
            self.o._profile = 'Second'
            return ['Alpha Mod']
        with patch.object(self.o, 'getFileOrigins', side_effect=drift):
            result = self.analyze(self.path, 'gone')
        self.assertFalse(result['complete'])
        self.assertEqual(result['snapshot']['state'], 'diverged')
        for row in result['files']:
            self.assertTrue(all(row[k] is None for k in ('winner', 'origins', 'provider', 'looseMember')))

    def test_intervening_lease_invalidates_analysis(self):
        def mutation(*args):
            self.svc.ctx.mutations.acquire('test', self.svc.ctx.boot_id).release()
            return True
        with patch.object(vfsverify, 'loose_member', side_effect=mutation):
            self.assertFalse(self.analyze(self.path)['complete'])

    def test_fresh_read_has_no_operation_receipt(self):
        import json
        import urllib.request
        from urllib.error import HTTPError
        runtime = importlib.import_module(common.NAME + '.runtime')
        get, post, fresh = self.svc.routes()
        store = self.svc.ctx.operations
        srv, _ = runtime.serve(0, runtime.make_handler('offline', get, post, store, fresh))
        try:
            url = 'http://127.0.0.1:%d/analyze/paths' % srv.server_address[1]
            def request(token):
                raw = json.dumps(dict(name='Alpha Mod', paths=[self.path])).encode()
                req = urllib.request.Request(url, data=raw, headers={'X-Token': token})
                with urllib.request.urlopen(req, timeout=5) as response:
                    return json.load(response)
            with self.assertRaises(HTTPError) as denied:
                request('wrong')
            self.assertEqual(denied.exception.code, 403)
            with patch.object(self.o, 'getFileOrigins', side_effect=[['Beta Mod'], []]):
                self.assertEqual(request('offline')['files'][0]['winner'], 'Beta Mod')
                self.assertIsNone(request('offline')['files'][0]['winner'])
            self.assertFalse(store.records)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_research_token_denies_by_default_before_dispatch(self):
        from http.client import HTTPConnection
        runtime = importlib.import_module(common.NAME + '.runtime')
        get, post, fresh = self.svc.routes()
        allowed = {('GET', path) for path in (
            '/help', '/session', '/events', '/ping', '/mods', '/mod/files', '/profiles',
            '/snapshot', '/plugins', '/dependencies', '/diagnostics', '/vfs', '/runtime/dll',
            '/overwrite', '/research/status')} | {('POST', path) for path in (
                '/snapshot/diff', '/vfs/lookup', '/vfs/verify', '/analyze/paths',
                '/research/start', '/research/cancel')}
        self.assertEqual(service_module.RESEARCH_ROUTES, allowed)
        self.assertTrue(all(path in (get if method == 'GET' else fresh) for method, path in allowed))
        self.assertEqual(self.svc.session()['capabilities']['researchRoutes'],
                         sorted(' '.join(pair) for pair in allowed))
        with self.assertRaises(ValueError):
            runtime.make_handler('full', get, post, research_token='full')
        called = []
        def stand_in(arg):
            called.append(arg)
            return {}
        for table in (get, post):
            table['/future'] = None
            table.update(dict.fromkeys(table, stand_in))
        store = self.svc.ctx.operations
        handler = runtime.make_handler('full', get, post, store, fresh,
                                       research_token='limited', research_routes=allowed)
        server, _ = runtime.serve(0, handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def request(method, path, *tokens):
            with_connection = HTTPConnection(*server.server_address, timeout=5)
            try:
                with_connection.putrequest(method, path)
                for value in tokens:
                    with_connection.putheader('X-Token', value)
                with_connection.endheaders()
                response = with_connection.getresponse()
                response.read()
                return response.status, response.getheader('X-Bridge-Access')
            finally:
                with_connection.close()
        for method in ('GET', 'POST'):
            for path in get.keys() | post.keys():
                expected = (200, 'research') if (method, path) in allowed else (403, None)
                self.assertEqual(request(method, path + '?apply=1', 'limited'), expected, (method, path))
        self.assertEqual(len(called), len(allowed))
        self.assertFalse(store.records)
        self.assertEqual(request('POST', '/run', 'limited', 'full'), (403, None))
        self.assertEqual(request('POST', '/run', 'full', 'limited'), (403, None))
        self.assertEqual(request('GET', '/future', 'full'), (200, 'full'))

    def test_active_lease_prevents_path_probes(self):
        lease = self.svc.ctx.mutations.acquire('test', self.svc.ctx.boot_id)
        try:
            with patch.object(self.o, 'getFileOrigins') as lookup, patch.object(vfsverify, 'loose_member') as disk:
                result = self.analyze(self.path)
                lookup.assert_not_called()
                disk.assert_not_called()
            self.assertFalse(result['complete'])
            self.assertEqual(result['files'][0]['status'], 'bridge-mutation-active')
        finally:
            lease.release()

    def test_path_timeout_withholds_partial_observations(self):
        def delayed(fn):
            if self.qt_calls:
                raise operations.JobPending(SimpleNamespace())
            return self.run_main(fn)
        with patch.object(self.reader, 'run_main', side_effect=delayed):
            result = self.analyze(self.path)
        self.assertFalse(result['complete'])
        self.assertIsNone(result['files'][0]['winner'])
        self.assertEqual(result['files'][0]['status'], 'native-sampling-timeout')

    def test_path_classifier_truth_table(self):
        for reason in (None, 'snapshot-diverged'):
            for origins in (None, [], ['A'], ['B', 'A']):
                for member in (None, False, True):
                    with self.subTest(reason=reason, origins=origins, member=member):
                        row = vfsverify.path_observation('p', 'A', origins, member, reason)
                        self.assertEqual(row['status'] == 'ok',
                                         reason is None and origins is not None and member is not None)
                        self.assertEqual(row['winner'], origins[0] if origins and not reason else None)
                        self.assertIs(row['looseMember'], None if reason else member)


    def test_batch_preserves_order_and_matches_single_reads(self):
        single_origins = self.svc.origins({'path': [self.path]})['origins']
        single_resolve = self.svc.resolve({'path': [self.path]})['real']
        self.qt_calls = 0
        native_rows = vfsverify.native_rows
        real_hash = vfsverify._hash_file

        def check_native(*args):
            self.assertTrue(self.in_qt)
            return native_rows(*args)

        def check_hash(*args):
            self.assertFalse(self.in_qt)
            return real_hash(*args)

        with patch.object(vfsverify, 'native_rows', side_effect=check_native), \
                patch.object(vfsverify, '_hash_file', side_effect=check_hash) as hash_calls:
            result = self.verify('meshes\\shared.nif', 'missing.esp', self.path)
        self.assertEqual(self.qt_calls, 2)
        self.assertEqual(hash_calls.call_count, 1)
        self.assertEqual(result['profile'], 'Claude')
        self.assertTrue(result['complete'])
        self.assertEqual(result['count'], 3)
        row, missing, repeated = result['files']
        self.assertEqual(row, repeated)
        self.assertEqual(row['path'], self.path)
        self.assertEqual(row['status'], 'verified')
        self.assertEqual(row['winner'], 'Beta Mod')
        self.assertEqual(row['origins'], single_origins)
        self.assertEqual(row['real'], single_resolve)
        self.assertEqual(row['sha256'], hashlib.sha256(self.real.read_bytes()).hexdigest())
        self.assertEqual(missing['status'], 'not-found')
        self.assertIsNone(missing['sha256'])
        evidence = result['snapshot']
        self.assertEqual(evidence['state'], 'no-observed-divergence')
        self.assertFalse(evidence['diskAtomic'])
        self.assertTrue(evidence['mappingRechecked'])
        self.assertIn('modOrderSha256', evidence['observations']['before'])
        self.assertIn('pluginOrderSha256', evidence['observations']['before'])

    def test_groups_native_archive_queries_by_requested_directory(self):
        with patch.object(self.o, 'findFileInfos', wraps=self.o.findFileInfos) as infos:
            result = self.verify('textures/alpha.dds', 'textures/gamma.dds', 'missing.esp')
        self.assertTrue(result['complete'])
        self.assertEqual([call.args[0] for call in infos.call_args_list], ['textures', 'textures'])

    def test_export_preserves_semicolons_in_paths_and_providers(self):
        name = 'Choice;2K'
        relative = 'meshes\\shared;new.nif'
        path = Path(self.fx.mod_path(name)) / 'meshes' / 'shared;new.nif'
        path.parent.mkdir(parents=True)
        path.write_bytes(b'fixture')
        self.o.refresh()
        self.o.modList().setActive(name, True)
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                result = self.svc.vfsexport({'legacyWalk': legacy})
                with open(result['csv'], encoding='utf-8', newline='') as stream:
                    rows = list(csv.DictReader(stream, delimiter=';'))
                self.assertEqual([row for row in rows if row['rel'] == relative],
                                 [{'rel': relative, 'winner': name,
                                   'archive': '', 'providers': name}])

    def test_export_distinguishes_unknown_origin_from_no_reported_archives(self):
        export = self.svc.vfsexport
        tree = export({})
        self.assertTrue(tree['complete'])
        self.assertEqual(tree['archiveOriginCoverage'], 'unknown')
        self.assertEqual(tree['archiveOriginsUnknown'], tree['files'])
        self.assertIsNone(tree['archiveInventoryComplete'])
        loose = export({'legacyWalk': True})
        self.assertEqual((loose['archiveOriginCoverage'], loose['fromArchive'],
                          loose['archiveOriginsUnknown']), ('reported', 0, 0))
        original = self.o.findFileInfos

        def mixed(directory, predicate):
            rows = original(directory, predicate)
            for row in rows:
                if row.filePath == str(self.real):
                    row.archive = 'Example.bsa'
                elif row.filePath.endswith('alpha.dds'):
                    del row.archive
            return rows

        with patch.object(self.o, 'findFileInfos', side_effect=mixed):
            whole = export({'legacyWalk': True})
            part = export({'path': 'meshes'})
            self.assertEqual(self.verify(self.path)['files'][0]['status'], 'archive-member')
            with patch.object(self.o, 'virtualFileTree', side_effect=RuntimeError('no tree')):
                fallback = export({})
        self.assertEqual((whole['archiveOriginCoverage'], whole['archiveOriginsUnknown'],
                          whole['fromArchive']), ('partial', 1, 1))
        self.assertEqual((part['archiveOriginCoverage'], part['fromArchive']), ('reported', 1))
        self.assertIn('Example.bsa', Path(part['csv']).read_text('utf-8'))
        self.assertFalse(fallback['complete'])
        self.assertEqual(fallback['archiveOriginCoverage'], 'partial')

    def test_root_and_nested_paths_follow_native_matching(self):
        with patch.object(self.o, 'findFileInfos', wraps=self.o.findFileInfos) as infos:
            result = self.verify('bETA.EsP', 'MeShEs\\ShArEd.NiF')
        self.assertTrue(result['complete'])
        self.assertEqual([call.args[0] for call in infos.call_args_list],
                         ['.', 'MeShEs', '.', 'MeShEs'])
        self.assertEqual([row['real'] for row in result['files']],
                         [self.o.resolvePath('Beta.esp'), str(self.real)])

    def test_invalid_batch_has_no_native_calls(self):
        self.reset_service(vfsVerifyPathLimit=2)
        for invalid in (None, {}, {'paths': [False]}, {'paths': []},
                        {'paths': ['foo', 'bar', 'baz']},
                        *({'paths': [self.path, path]} for path in
                          ('../x', '/x', 'C:/x', 'file:stream', 'a//b', 'a/./b',
                           'dir/NUL.txt', 'end. ', 'a\0b', '\ud800', 'x' * 1025))):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.reader.vfs_verify(invalid)
        self.assertEqual(self.qt_calls, 0)

    def test_advertised_capacity_accepts_one_large_batch(self):
        capabilities = self.svc.session()['capabilities']
        self.assertIs(capabilities['vfsBatchVerification'], True)
        self.assertEqual(capabilities['vfsBatchPathLimit'], 256)
        for count in (152, 256):
            with self.subTest(count=count):
                paths = [self.path] + ['unused/sample-%d.nif' % i for i in range(count - 1)]
                before = self.qt_calls
                result = self.svc.vfs_verify({'paths': paths, 'expectedProfile': 'Claude'})
                self.assertEqual(self.qt_calls - before, 2)
                self.assertEqual(result['count'], count)
                self.assertIs(result['complete'], True)
                self.assertIs(result['snapshot']['mappingRechecked'], True)
                self.assertEqual([row['path'] for row in result['files']], paths)
                self.assertEqual([row['status'] for row in result['files']],
                                 ['verified'] + ['not-found'] * (count - 1))

    def test_loading_an_existing_limit_does_not_rewrite_it(self):
        path = Path(self.fx.root) / 'test-config.json'
        self.assertEqual(config.Config.load(path).vfs_path_limit(), 256)
        for raw, expected in ((b'{}', 256), (b'{"vfsVerifyPathLimit":128}', 128),
                              (b'{"vfsVerifyPathLimit":true}', 0)):
            path.write_bytes(raw)
            self.assertEqual(config.Config.load(path).vfs_path_limit(), expected)
            self.assertEqual(path.read_bytes(), raw)

    def test_configured_capacity_and_hard_limit_agree_with_advertisement(self):
        for configured, effective in ((128, 128), (1, 1), (4096, 256)):
            with self.subTest(configured=configured):
                self.reset_service(vfsVerifyPathLimit=configured)
                capabilities = self.svc.session()['capabilities']
                self.assertIs(capabilities['vfsBatchVerification'], True)
                self.assertEqual(capabilities['vfsBatchPathLimit'], effective)
                paths = ['unused/sample-%d.nif' % i for i in range(effective + 1)]
                before = self.qt_calls
                self.assertTrue(self.svc.vfs_verify({'paths': paths[:-1]})['complete'])
                self.assertEqual(self.qt_calls - before, 2)
                with self.assertRaises(ValueError):
                    self.svc.vfs_verify({'paths': paths})
                self.assertEqual(self.qt_calls - before, 2)

    def test_disabled_capacity_is_advertised_and_does_no_native_work(self):
        for configured in (0, -1, False, True, None, '128', 1.5, []):
            with self.subTest(configured=configured):
                self.reset_service(vfsVerifyPathLimit=configured)
                capabilities = self.svc.session()['capabilities']
                self.assertIs(capabilities['vfsBatchVerification'], False)
                self.assertEqual(capabilities['vfsBatchPathLimit'], 0)
                with self.assertRaises(ValueError):
                    self.svc.vfs_verify({'paths': [self.path]})
        self.assertEqual(self.qt_calls, 0)

    def test_batch_consumers_enforce_the_same_limit_before_native_sampling(self):
        preview = dict(action='remove', mod='Alpha Mod')
        for configured, count in ((256, 257), (2, 3), (0, 1)):
            self.reset_service(vfsVerifyPathLimit=configured)
            caps = self.svc.session()['capabilities']
            self.assertIs(caps['vfsOriginsOnly'], configured > 0)
            self.assertIs(caps['modPathAnalysis'], configured > 0)
            paths = [self.path] * count
            for fn, body in ((self.svc.vfs_verify, {}), (self.svc.vfs_lookup, {}),
                             (self.svc.vfs_lookup, dict(fields=['origins'])),
                             (self.svc.analyze_paths, dict(name='Alpha Mod')),
                             (self.svc.mods_preview, preview)):
                with self.subTest(limit=configured, route=fn.__name__), self.assertRaises(ValueError):
                    fn(dict(body, paths=paths))
        with self.assertRaisesRegex(ValueError, 'vfsVerifyPathLimit'):
            self.svc.dll({'path': ['SKSE/Plugins/Example.dll']})
        self.assertEqual(self.qt_calls, 0)
        self.assertFalse(self.svc.mods_preview(preview)['applied'])

    def test_expected_profile_checked_in_native_job(self):
        for expected in ({'expectedProfile': 'Second'}, {'expectedInstance': 'wrong'},
                         {'expectedServerBootId': 'retired'}):
            with self.subTest(expected=expected), \
                    patch.object(vfsverify, 'native_rows') as collect, self.assertRaises(ValueError):
                self.verify(self.path, **expected)
                collect.assert_not_called()
        self.assertTrue(self.verify(self.path, expectedProfile='Claude')['complete'])

    def test_archive_member_never_hashes_loose_lookalike(self):
        def archived(directory, predicate):
            info = SimpleNamespace(filePath=str(self.real), origins=self.o.getFileOrigins(self.path),
                                   archive='fixture.bsa')
            return [info] if directory == 'meshes' and predicate(info) else []

        with patch.object(self.o, 'findFileInfos', side_effect=archived), \
                patch.object(vfsverify, '_hash_file') as hash_calls:
            result = self.verify(self.path)
        hash_calls.assert_not_called()
        self.assertFalse(result['complete'])
        row = result['files'][0]
        self.assertEqual(row['winner'], 'Beta Mod')
        self.assertEqual(row['status'], 'archive-member')
        self.assertEqual(row['archive'], 'fixture.bsa')
        self.assertIsNone(row['real'])
        self.assertIsNone(row['sha256'])

    def test_archive_or_origin_uncertainty_rejects_digest(self):
        for replacement in ([], [SimpleNamespace(filePath=str(self.real), archive='',
                                                 origins=['unrelated'])]):
            with self.subTest(replacement=replacement), \
                    patch.object(self.o, 'findFileInfos', return_value=replacement), \
                    patch.object(vfsverify, '_hash_file') as hash_calls:
                result = self.verify(self.path)
            hash_calls.assert_not_called()
            self.assertFalse(result['complete'])
            self.assertEqual(result['files'][0]['status'], 'native-unavailable')

    def test_missing_backing_file_differs_from_missing_vfs_entry(self):
        self.real.unlink()
        result = self.verify(self.path, 'not-there')
        self.assertFalse(result['complete'])
        self.assertEqual([row['status'] for row in result['files']], ['file-missing', 'not-found'])

    def test_non_regular_and_unreadable_files_have_independent_status(self):
        with patch.object(vfsverify, '_open_shared_read', side_effect=PermissionError):
            self.assertEqual(self.verify(self.path)['files'][0]['status'], 'file-unreadable')
        self.real.unlink()
        self.real.mkdir()
        self.assertEqual(self.verify(self.path)['files'][0]['status'], 'not-regular-file')

    def test_byte_budget_counts_distinct_files_without_hiding_later_small_file(self):
        size = self.real.stat().st_size
        self.reset_service(vfsVerifyByteLimit=size + 5)
        small = Path(self.o.resolvePath('Beta.esp'))
        small.write_bytes(b'12345')
        result = self.verify(self.path, 'Alpha.esp', self.path, 'Beta.esp')
        self.assertEqual([row['status'] for row in result['files']],
                         ['verified', 'byte-limit', 'verified', 'verified'])
        self.assertFalse(result['complete'])

    def test_expired_time_budget_skips_payload_read(self):
        self.reset_service(vfsVerifyTimeoutSec=0)
        with patch.object(vfsverify, '_hash_file') as hash_calls:
            result = self.verify(self.path)
        hash_calls.assert_not_called()
        self.assertEqual(result['files'][0]['status'], 'time-limit')

    def test_a_final_read_crossing_the_deadline_withholds_digest(self):
        size = self.real.stat().st_size
        with patch.object(vfsverify.time, 'monotonic', side_effect=(1, 3)):
            status, digest, stamp, read = vfsverify._hash_file(str(self.real), size, deadline=2)
        self.assertEqual((status, digest, stamp, read), ('time-limit', None, None, size))

    def test_file_replaced_after_hash_is_rejected_even_with_same_size_and_mtime(self):
        hash_rows = vfsverify.hash_rows

        def replace(*args):
            data = hash_rows(*args)
            old = self.real.stat()
            replacement = self.real.with_suffix('.replacement')
            replacement.write_bytes(b'x' * old.st_size)
            os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
            os.replace(replacement, self.real)
            return data

        with patch.object(vfsverify, 'hash_rows', side_effect=replace):
            result = self.verify(self.path)
        self.assertFalse(result['complete'])
        self.assertEqual(result['files'][0]['status'], 'file-changed')
        self.assertIsNone(result['files'][0]['sha256'])

    def test_hash_open_shares_rename_and_delete(self):
        payload = self.real.read_bytes()
        with vfsverify._open_shared_read(self.real) as handle:
            self.real.replace(self.real.with_suffix('.renamed'))
            self.assertEqual(handle.read(), payload)

    @unittest.skipUnless(os.name == 'nt', 'Windows extended-length IO')
    def test_long_loose_file_retains_native_name_and_rechecks_same_object(self):
        mod = 'Alpha Mod'
        source = Path(self.fx.path('mods', mod))
        path = 'textures/' + 'a' * 118 + '/' + 'b' * 119 + '/long.dds'
        original = str(source / path)
        disk = Path('\\\\?\\' + original)
        self.assertGreater(len(original), 260)
        self.assertEqual(vfsverify.disk_path(original), str(disk))
        self.assertEqual(vfsverify.disk_path(str(disk)), str(disk))
        self.assertEqual(vfsverify.disk_path(r'\\server\share\mod'), r'\\?\UNC\server\share\mod')
        self.assertEqual(vfsverify.disk_path('relative'), 'relative')
        for folder in [disk.parent.parent, disk.parent]:
            folder.mkdir()
            self.addCleanup(folder.rmdir)
        disk.write_bytes(b'long')
        self.addCleanup(disk.unlink)
        self.o._vfs[self.o._norm(path)] = ([mod], original)
        with patch.object(vfsverify, '_open_shared_read', wraps=vfsverify._open_shared_read) as opened:
            row, = self.verify(path)['files']
        opened.assert_called_once_with(str(disk))
        self.assertEqual(row['real'], original)
        self.assertEqual(row['status'], 'verified')
        self.assertEqual(row['sha256'], hashlib.sha256(b'long').hexdigest())
        self.assertTrue(self.analyze(path, name=mod)['files'][0]['looseMember'])
        self.assertIn(path, self.reader.mod_files({'name': mod})['files'])
        disk.write_bytes(b'replaced')
        self.assertEqual(self.verify(path)['files'][0]['sha256'], hashlib.sha256(b'replaced').hexdigest())

    def test_native_profile_change_disqualifies_every_row(self):
        hash_rows = vfsverify.hash_rows

        def change_profile(*args):
            self.o._profile = 'Second'
            return hash_rows(*args)

        with patch.object(vfsverify, 'hash_rows', side_effect=change_profile):
            result = self.verify(self.path, 'missing.esp')
        self.assertEqual(result['snapshot']['state'], 'diverged')
        self.assertEqual(result['snapshot']['observations']['after']['profile'], 'Second')
        self.assertFalse(result['complete'])
        self.assertEqual([row['status'] for row in result['files']], ['snapshot-diverged'] * 2)
        self.assertIsNone(result['files'][0]['sha256'])

    def test_native_mapping_change_without_profile_change_disqualifies_hash(self):
        hash_rows = vfsverify.hash_rows
        alternate = self.fx.mod_path('Alpha Mod')

        def change_mapping(*args):
            real = str(Path(alternate) / 'meshes' / 'shared.nif')
            path = self.o._norm(self.path)
            self.o._vfs[path] = (['Alpha Mod', 'Beta Mod'], real)
            return hash_rows(*args)

        with patch.object(vfsverify, 'hash_rows', side_effect=change_mapping):
            result = self.verify(self.path)
        self.assertEqual(result['snapshot']['reason'], 'native-mapping-changed')
        self.assertEqual(result['files'][0]['status'], 'snapshot-diverged')
        self.assertIsNone(result['files'][0]['sha256'])

    def test_completed_bridge_mutation_is_detectable_without_visible_state_change(self):
        hash_rows = vfsverify.hash_rows

        def mutation(*args):
            lease = self.svc.ctx.mutations.acquire('test', self.svc.ctx.boot_id)
            lease.release()
            return hash_rows(*args)

        with patch.object(vfsverify, 'hash_rows', side_effect=mutation):
            result = self.verify(self.path)
        self.assertEqual(result['snapshot']['state'], 'diverged')
        self.assertEqual(result['files'][0]['status'], 'snapshot-diverged')
        self.assertIsNone(result['files'][0]['sha256'])

    def test_active_mutation_and_concurrent_verification_abort_before_sampling(self):
        lease = self.svc.ctx.mutations.acquire('test', self.svc.ctx.boot_id)
        try:
            active = self.verify(self.path)
        finally:
            lease.release()
        self.assertEqual(active['snapshot']['reason'], 'bridge-mutation-active')
        self.assertEqual(active['files'][0]['status'], 'not-run')

        with self.reader._vfs_verification:
            concurrent = self.verify(self.path)
        self.assertEqual(concurrent['snapshot']['reason'], 'verification-in-progress')
        self.assertEqual(concurrent['files'][0]['status'], 'not-run')
        self.assertEqual(self.qt_calls, 0)

    def test_started_native_sample_timeout_reports_whole_batch_incomplete(self):
        for timed_out_sample in (1, 2):
            with self.subTest(sample=timed_out_sample):
                self.qt_calls = 0

                def call(fn):
                    if self.qt_calls == timed_out_sample - 1:
                        raise operations.JobPending(SimpleNamespace())
                    return self.run_main(fn)

                with patch.object(self.reader, 'run_main', side_effect=call):
                    result = self.verify(self.path)
                self.assertFalse(result['complete'])
                self.assertEqual(result['snapshot']['reason'], 'native-sampling-timeout')
                self.assertEqual(result['files'][0]['status'], 'not-run')
                self.assertIsNone(result['files'][0]['sha256'])
        self.assertTrue(self.verify(self.path)['complete'])

    def test_two_native_snapshots_detect_plugin_state_without_mod_reordering(self):
        hash_rows = vfsverify.hash_rows

        def change_plugin(*args):
            self.o.pluginList().setState('Beta.esp', fake_mo2.PluginState.ACTIVE)
            return hash_rows(*args)

        with patch.object(vfsverify, 'hash_rows', side_effect=change_plugin):
            result = self.verify(self.path)
        self.assertEqual(result['snapshot']['state'], 'diverged')
        self.assertEqual(result['files'][0]['status'], 'snapshot-diverged')


if __name__ == '__main__':
    unittest.main()

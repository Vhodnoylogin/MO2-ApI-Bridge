"""Compare small read operations with the aggregate contracts on a fake profile."""
from copy import deepcopy
import hashlib
from io import BytesIO
from itertools import product
import json
import os
from pathlib import Path
import re
import shutil
import struct
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import fake_mo2
fake_mo2.install()
import common

bridge = common.import_package(with_mobase=True)
services = bridge.services
try:
    from PyQt6.QtCore import QSettings
except ImportError:
    QSettings = None


class Inspection(unittest.TestCase):
    def test_three_plugin_cascades_against_fixed_point(self):
        # All 512 directed graphs, including cycles. A link is satisfied in
        # memory or on disk, never by combining two different views.
        names = 'abc'
        sets = [{k for i, k in enumerate(names) if mask & (1 << i)} for mask in range(8)]
        for dependencies in product(sets, repeat=3):
            graph = dict(zip(names, dependencies))
            masters = {key: [m.upper() for m in deps] for key, deps in graph.items()}
            for memory, disk in product(sets, repeat=2):
                edges = services.loadorder.dependent_index(masters, memory, disk)
                for disabled in sets:
                    expected = disabled.copy()
                    for _ in names:
                        expected.update(k for k in names for view in (memory, disk)
                                        if k in view and graph[k] & view & expected)
                    actual = services.loadorder.cascade_dependents(disabled, edges)
                    if actual != expected:
                        self.fail((graph, memory, disk, disabled, expected, actual))

    def setUp(self):
        self.fx = fake_mo2.Fixture()
        self.addCleanup(self.fx.cleanup)
        self.o = self.fx.organizer
        self.pl = self.o.pluginList()
        self.in_qt = False
        self.turns = 0
        self.svc = services.Services(self.o, self.qt, '')
        self.get, self.post, self.fresh = self.svc.routes()

    def qt(self, f, **kwargs):
        self.assertFalse(self.in_qt)
        self.in_qt = True
        self.turns += 1
        try:
            return f()
        finally:
            self.in_qt = False

    def test_help_covers_each_binding_and_fresh_post_reads(self):
        doc = self.get['/help']({})['markdown']
        self.assertNotRegex(doc, r'[\u0400-\u04ff]')
        self.assertEqual(doc.split('\n## ', 1)[1].splitlines()[0], 'Another MO2 instance blocks launch')
        rows = re.findall(r'^\| (GET|POST) (/[^ ]+) \| (\S+) ', doc, re.M)
        expected = [('GET', route) for route in self.get] + [('POST', route) for route in self.post]
        self.assertCountEqual([(method, path) for method, path, _ in rows], expected)
        self.assertEqual(self.fresh, {'/research/start', '/research/cancel',
                                     '/vfs/verify', '/analyze/paths', '/snapshot/diff',
                                     '/mods/preview', '/run/preview', '/fomod/plan', '/fomod/validate', '/vfs/lookup'})
        self.assertTrue(all(mode == 'R' and method == 'POST' for method, path, mode in rows
                            if path in self.fresh))

    def test_optional_research_rejects_missing_and_malformed_packages(self):
        root = Path(self.fx.root) / 'uninstalled-extension'
        jobs = services.research_jobs
        with patch.object(jobs, 'ROOT', root), patch.object(jobs.subprocess, 'Popen') as spawn:
            def check(reason):
                caps = self.svc.session()['capabilities']['research']
                self.assertEqual(caps['reason'], reason)
                self.assertFalse(caps['available'])
                self.assertEqual(self.svc.research_status({})['state'], 'idle')
                with self.assertRaisesRegex(ValueError, reason):
                    self.svc.research_start({'mode': 'saved'})
            check('notInstalled')
            root.mkdir()
            manifest = root / 'manifest.json'
            manifest.write_bytes(b'{')
            check('invalidManifest')
            manifest.write_bytes(b'{"extension":"research","version":"0","protocolVersion":1,"target":"windows-x64"}')
            check('incompatible')
            previous = dict(extension='research', version=jobs.__version__, protocolVersion=1, target='windows-x64')
            manifest.write_text(json.dumps(previous))
            check('incompatible')
            manifest.write_text(json.dumps(dict(previous, protocolVersion=jobs.PROTOCOL, sha256={})))
            check('invalidManifest')
            self.assertEqual(self.turns, 0)
            spawn.assert_not_called()

    def test_compatibility_finding_filters_page_before_returning_original_indices(self):
        research = services.research_jobs.Research(self.svc)
        rows = [dict(level=level, subject='A.esp', rule='record', examples=[dict(path=r'Meshes\Тест.NIF')])
                for level in ('review', 'risk', 'gap', 'risk', 'error')]
        result = dict(profiles=[dict(findings=rows)])
        job = dict(state='done', terminal=True, mode='compatibility', result=result)
        research.jobs.append(job)
        path = '/profiles/0/findings'
        page = research.status(dict(select=[path], level=['risk'], q=['  meshes/ТЕСТ.nif '],
                                    offset=['1'], limit=['1']))
        self.assertEqual((page['offset'], page['total'], page['unfilteredTotal']), (1, 2, 5))
        self.assertEqual((page['sourceIndices'], page['result']), ([3], rows[3:4]))
        self.assertEqual(research.status(dict(select=path + '/3'))['result'], rows[3])
        self.assertEqual(research.status(dict(select=path, level='gap'))['sourceIndices'], [2])
        self.assertEqual(research.status(dict(select=path, q='none'))['result'], [])
        self.assertNotIn('sourceIndices', research.status(dict(select=path, limit='1')))
        self.assertEqual(research.status({})['result'], result)
        for query in (dict(level='warning'), dict(q=['a', 'b']), dict(q='a', limit='0'),
                      dict(select='summary', level='risk'), dict(select='/profiles', q='a'),
                      dict(select=path + '/1', q='a'), dict(select='/profiles/00/findings', q='a')):
            with self.assertRaises(ValueError):
                research.status(dict({'select': path}, **query))
        research.jobs.appendleft(dict(job, mode='saved'))
        with self.assertRaises(ValueError):
            research.status(dict(select=path, q='record'))

    def test_compatibility_frames_require_complete_ordered_delivery(self):
        jobs = services.research_jobs
        profiles = [dict(profile=name, counts={}) for name in ['A', 'B']]
        a, b = [dict(profile=p) for p in profiles]
        header = dict(result=dict(profiles=['A', 'B'], readComplete=True))
        request = dict(request=dict(mode='compatibility'))

        def receive(*messages, code=0):
            reply = b''.join(json.dumps(m).encode() + b'\n' for m in messages)
            proc = Mock(stdin=BytesIO(), stdout=BytesIO(reply))
            proc.wait.return_value = code
            return self.svc.research._exchange(proc, request)

        self.assertEqual(receive(a, b, header)['profiles'], profiles)
        for stream in ((header,), (a,), (a, header), (b, a, header), (a, a, header),
                       (a, b, dict(error='unstable')), (a, dict(read='session', body=None))):
            with self.subTest(stream=stream), self.assertRaises(ValueError):
                receive(*stream)
        with self.assertRaises(ValueError):
            receive(a, b, header, code=1)
        with patch.object(jobs, 'MAX_COMPATIBILITY', 100), self.assertRaisesRegex(ValueError, 'exceeds'):
            receive(a, b, header)
        with patch.object(jobs, 'MAX_FRAME', 100), self.assertRaisesRegex(ValueError, 'oversized'):
            receive(dict(profile=dict(profile='A', payload='x'*150)), b, header)

    def test_research_rejects_untrusted_fields_and_non_read_callbacks(self):
        for params in [dict(), dict(mode=[]), dict(mode='run'), dict(mode='saved', profile='../other'),
                       dict(mode='saved', instance='other'), dict(mode='project', output='other'),
                       dict(mode='project', paths=['Root/foo'], view='vfs'),
                       dict(mode='observe', pins=[], paths=[]), dict(mode='observe', paths=['../foo']),
                       dict(mode='observe', pins=[{}]), dict(mode='observe', token='X')]:
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.svc.research_start(params)
        for route in ['run', 'toggle', 'profiles/select', 'vfsexport', 'research/start', 'updates', 'window']:
            for body in (None, {}):
                with self.assertRaises(ValueError):
                    self.svc.research._read(route, body)
        self.assertEqual(self.turns, 0)

    def test_readmes_link_to_the_reference_without_repeating_routes(self):
        for root in (Path(common.ROOT).parent, Path(common.ROOT) / 'docs/plugin'):
            for name in ('README.md', 'README.ru.md'):
                with self.subTest(root=root, name=name):
                    text = (root / name).read_text(encoding='utf-8')
                    self.assertEqual(text.count('```') % 2, 0)
                    self.assertIn('](LICENSE)' if root == Path(common.ROOT).parent else '](../../../LICENSE)', text)
                    links = re.findall(r'\]\(([^)]*API\.md)\)', text)
                    self.assertEqual([(root / link).resolve() for link in links],
                                     [services.API_DOCUMENT])
                    for route in self.get.keys() | self.post.keys():
                        self.assertNotIn('`' + route + '`', text)
                    self.assertNotRegex(text, r'\b(?:GET|POST) /')

    def test_event_poll_does_not_touch_qt_and_handles_loss_and_restart(self):
        log = self.svc.event_log
        callbacks = {}
        def register(callback):
            callbacks['states'] = callback
            return True
        ml = self.o.modList()
        with patch.object(ml, 'onModStateChanged', side_effect=register, create=True) as hook:
            log.start(self.o, self.svc.loadorder.order_refresh)
            log.start(self.o, self.svc.loadorder.order_refresh)
            hook.assert_called_once()
        read = self.get['/events']
        initial = read({})
        self.assertTrue(initial['hooks']['onModStateChanged'])
        self.assertFalse(initial['hooks']['onModInstalled'])
        callbacks['states']({'Alpha Mod': 1, 'Beta Mod': 0})
        self.pl.emit_refreshed()
        result = read({'after': [str(initial['cursor'])], 'serverBootId': initial['serverBootId']})
        self.assertEqual([e['type'] for e in result['events']], ['mods.state', 'plugins.refreshed'])
        self.assertEqual(result['events'][0]['names'], ['Alpha Mod', 'Beta Mod'])
        self.assertFalse(read({'after': str(result['cursor'])})['events'])
        self.assertFalse(read({})['events'])
        self.assertTrue(read({'after': '0', 'serverBootId': 'retired'})['lost'])
        self.assertTrue(read({'after': '900'})['lost'])
        for _ in range(256):
            callbacks['states']({str(n): 1 for n in range(33)})
        full = read({'after': '2'})
        self.assertEqual(len(full['events']), 256)
        self.assertEqual(full['events'][0]['count'], 33)
        self.assertNotIn('names', full['events'][0])
        self.assertTrue(read({'after': '1'})['lost'])
        self.assertEqual(read({'after': '1'})['events'], [])
        for bad in ('-1', 'x'):
            with self.assertRaises(ValueError):
                read({'after': bad})
        self.assertEqual(self.turns, 0)
        self.assertEqual(len(self.pl._refreshed_callbacks), 1)
        lease = self.svc.ctx.mutations.acquire('pluginState', self.svc.ctx.boot_id)
        during = read({})['mutation']
        lease.release()
        self.assertTrue(during['active'])
        self.assertEqual(read({})['mutation'], dict(during, active=False))
        self.assertNotEqual(initial['mutation']['generation'], during['generation'])
        log.start(self.o, self.svc.loadorder.order_refresh)
        self.assertEqual(read({'after': '0'})['events'], [])
        self.assertEqual(len(self.pl._refreshed_callbacks), 1)

    def test_filtered_edges_and_fallback_uncertainty_follow_active_masters(self):
        self.pl._masters.update({'Alpha.esp': ['Beta.esp'], 'Gamma.esl': ['ALPHA.esp']})
        graph = self.get['/dependencies']
        q = {'plugin': 'alpha.esp'}
        self.assertEqual(len(graph(q)['edges']), 2)
        for direction, name in [('masters', 'Alpha.esp'), ('dependents', 'Gamma.esl')]:
            edges = graph(dict(q, direction=direction))['edges']
            self.assertEqual([e['plugin'] for e in edges], [name])
        with patch.object(self.pl, 'masters', wraps=self.pl.masters) as read, \
                patch.object(self.pl, 'state', side_effect=AssertionError):
            graph(dict(q, direction='masters'))
            read.assert_called_once_with('Alpha.esp')
        for bad in [dict(direction='masters'), dict(q, direction='up'), dict(q, mod='Alpha Mod'),
                    {'plugin': 'Missing.esp'}]:
            with self.assertRaises(ValueError):
                graph(bad)
        for origins, alternatives in [(['Alpha Mod'], []),
                (['Alpha Mod', 'Other', 'Third'], ['Other', 'Third']), (['Other'], None), ([], None)]:
            with patch.object(self.o, 'getFileOrigins', return_value=origins) as lookup, \
                    patch.object(services.inspection, 'dependent_index',
                                 wraps=services.inspection.dependent_index) as build:
                result = graph({'mod': 'Alpha Mod'})
                build.assert_called_once()
                lookup.assert_called_once_with('Alpha.esp')
                self.assertEqual(result['providerEvidence'][0]['alternatives'], alternatives)
                self.assertEqual(result['conditional'], [] if alternatives == [] else ['Alpha.esp', 'Gamma.esl'])
        with patch.object(self.o, 'getFileOrigins', side_effect=RuntimeError):
            result = graph({'mod': 'Alpha Mod'})
        self.assertIsNone(result['providerEvidence'][0]['origins'])
        self.assertEqual(result['conditional'], result['affected'])

    def test_provider_only_lookup_skips_resolution_and_distinguishes_unknown(self):
        paths = ['meshes/shared.nif', 'missing', 'unknown', 'meshes/shared.nif']
        providers = self.o.getFileOrigins
        def probe(path):
            if path == 'unknown':
                raise RuntimeError()
            return providers(path)
        lookup = self.post['/vfs/lookup']
        with patch.object(self.o, 'resolvePath', side_effect=AssertionError) as resolve, \
                patch.object(self.o, 'findFileInfos', side_effect=AssertionError) as infos, \
                patch.object(self.o, 'getFileOrigins', side_effect=probe) as calls:
            result = lookup(dict(paths=paths, fields=['origins']))
            self.assertEqual(calls.call_count, 3)
            resolve.assert_not_called()
            infos.assert_not_called()
        self.assertFalse(result['complete'])
        rows = result['files']
        self.assertEqual([r['path'] for r in rows], paths)
        self.assertEqual([r['status'] for r in rows], ['found', 'not-found', 'native-unavailable', 'found'])
        self.assertEqual(rows[0]['origins'], ['Beta Mod', 'Alpha Mod'])
        self.assertIsNone(rows[2]['origins'])
        self.assertNotIn('real', rows[0])
        for fields in ('origins', [], None, ['sha256'], ['origins', 'real']):
            with self.assertRaises(ValueError):
                lookup(dict(paths=paths, fields=fields))

    def test_conflicts_and_filtered_inventories_preserve_data_paths(self):
        q = dict(name='Alpha Mod')
        analysis = self.get['/analyze'](q)
        with patch.object(self.svc.reader, 'mod', side_effect=AssertionError) as card:
            result = self.get['/mod/conflicts'](q)
            card.assert_not_called()
            self.assertNotIn('card', result)
            self.assertNotIn('plugins', result)
            self.assertEqual(result['conflicts'], analysis['conflicts'])
        page = self.get['/mod/files'](dict(q, path='meshes'))
        self.assertEqual(page['files'], ['meshes/shared.nif'])
        summary = self.get['/mod/conflicts'](dict(q, path='meshes', limit='0'))
        self.assertEqual(summary['files'], 1)
        self.assertEqual(summary['conflicts']['losesCount'], 1)
        self.assertEqual(summary['conflicts']['loses'], [])
        for path in ('../Beta Mod', 'meshes/..', '/outside', 'sub:alternate'):
            for fn in [self.get['/mod/files'], self.get['/mod/conflicts'], self.post['/vfsexport']]:
                with self.assertRaises(ValueError):
                    fn(dict(q, path=path))
        for bad in [dict(q, expectedProfile='Other'), dict(q, limit='-1'), dict(name='Absent')]:
            with self.assertRaises(ValueError):
                self.get['/mod/conflicts'](bad)

    def test_dirs_and_export_use_the_native_root_and_scope_without_mod_tree_walk(self):
        with patch.object(self.o, 'listDirectories', wraps=self.o.listDirectories) as listing:
            dirs = self.get['/vfs']({'kind': 'dirs'})
            self.assertEqual(dirs['path'], '.')
            self.assertIn('meshes', dirs['dirs'])
            listing.assert_called_once_with('')
        with patch.object(self.o, 'modList', side_effect=AssertionError):
            export = self.post['/vfsexport']
            whole = export({'legacyWalk': True})
            part = export({'path': 'meshes'})
        self.assertEqual(whole['files'], 7)
        self.assertNotEqual(whole['csv'], part['csv'])
        self.assertEqual(part['files'], 1)
        self.assertIn('meshes\\shared.nif', Path(part['csv']).read_text(encoding='utf-8'))

    def test_priority_noop_fixed_and_clamped_positions(self):
        self.svc.guard.refusal = lambda *_: None
        ml = self.o.modList()
        change = self.post['/mods/priority']
        body = {'mod': 'Alpha Mod', services.DANGER_KEY: services.DANGER_VALUE}
        with patch.object(ml, 'setPriority', return_value=True) as setter:
            self.assertTrue(change(dict(body, priority=0))['applied'])
            setter.assert_not_called()
            refused = change(dict(body, priority=2))
            self.assertFalse(refused['applied'])
            self.assertFalse(refused['reconciliationRequired'])
            self.assertEqual(self.o.refreshed, 0)
        result = change(dict(body, priority=999))
        self.assertFalse(result['applied'])
        self.assertEqual(result['to'], 3)
        self.assertTrue(result['reconciliationRequired'])
        self.assertTrue(change(dict(result['undo']['body'], **body))['applied'])

    def test_batch_toggle_only_changes_needed_mods_and_returns_guarded_inverse(self):
        self.svc.guard.refusal = lambda *_: None
        ml = self.o.modList()
        names = ['Alpha Mod', 'Delta Mod', 'Beta Mod']
        toggle = self.post['/toggle']
        body = dict(mods=names, active=False)
        saved = Path(self.o.profilePath(), 'modlist.txt')
        original = saved.read_bytes()
        with patch.object(ml, 'setActive', wraps=ml.setActive) as setter:
            result = toggle(body)
            setter.assert_called_once_with(['Alpha Mod', 'Beta Mod'], False)
            self.assertTrue(result['applied'], result)
            self.assertEqual(result['nativeCount'], 2)
            self.assertEqual([row['mod'] for row in result['mods']], names)
            self.assertTrue(all(row['persisted'] for row in result['mods']))
            self.assertEqual(result['changed'], ['Alpha Mod', 'Beta Mod'])
            self.assertEqual([row['plugin'] for row in result['pluginEffects']['changes']],
                             ['Alpha.esp', 'Beta.esp'])
            self.assertIsNone(toggle(body)['undo'])
            self.assertEqual(setter.call_count, 1)
            undo = result['undo']['body']
            self.assertTrue(toggle(undo)['applied'])
            self.assertEqual(saved.read_bytes(), original)
            self.assertEqual(toggle(undo)['reason'], 'modStateChanged')
            self.assertEqual(setter.call_count, 2)

    def test_batch_validation_does_not_apply_a_valid_prefix(self):
        self.svc.guard.refusal = lambda *_: None
        ml = self.o.modList()
        body = dict(mods=['Alpha Mod', 'Beta Mod'], active=False)
        with patch.object(ml, 'setActive') as setter:
            for args in [dict(mod='Gamma Mod'), dict(mods=[]), dict(mods='Alpha Mod'),
                         dict(mods=['Alpha Mod', 'ALPHA MOD']), dict(mods=['Alpha Mod', 'Absent']),
                         dict(active='nope'), dict(expectedStates={'Alpha Mod': True}),
                         dict(expectedStates={'Alpha Mod': 1, 'Beta Mod': True}),
                         dict(expectedProfile='wrong')]:
                with self.assertRaises(ValueError):
                    self.svc.toggle(dict(body, **args))
            ml._essential.add('Beta Mod')
            self.assertEqual(self.svc.toggle(body)['reason'], 'modNotToggleable')
            self.svc.guard.refusal = lambda *_: dict(busy=True)
            self.assertEqual(self.svc.toggle(body)['reason'], 'busy')
            setter.assert_not_called()

    def test_batch_count_is_not_success_and_undo_covers_only_observed_changes(self):
        self.svc.guard.refusal = lambda *_: None
        ml = self.o.modList()
        change = ml.setActive
        body = dict(mods=['Alpha Mod', 'Beta Mod'], active=False)
        def partial(names, active):
            change(names[0], active)
            return len(names)
        with patch.object(ml, 'setActive', side_effect=partial):
            status, result = self.svc.ctx.operations.invoke('/toggle', body, self.svc.toggle)
        self.assertEqual(status, 500)
        self.assertFalse(result['applied'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['reason'], 'nativeToggleMismatch')
        self.assertEqual(result['undo']['body']['mods'], ['Alpha Mod'])
        self.assertTrue(self.svc.toggle(result['undo']['body'])['applied'])
        def switch(names, active):
            self.o._profile = 'Second'
            return len(names)
        with patch.object(ml, 'setActive', side_effect=switch):
            result = self.svc.toggle(body)
        self.assertFalse(result['profileStillCurrent'])
        self.assertIsNone(result['undo'])
        self.assertIsNone(result['pluginEffects'])
        self.assertTrue(all(row['active'] is None for row in result['mods']))

    def test_preview_shares_one_origin_sample_without_mixing_response_fields(self):
        preview = self.post['/mods/preview']
        body = dict(mod='Alpha Mod', active=False, paths=['Alpha.esp', 'Alpha.esp'])
        with patch.object(self.pl, 'loadOrder', side_effect=AssertionError), \
                patch.object(self.o, 'getFileOrigins', side_effect=[['Alpha Mod'], OSError()]) as sample:
            first = preview(body)
            sample.assert_called_once_with('Alpha.esp')
            second = preview(body)
            self.assertEqual(sample.call_count, 2)
        for result, origins in [(first, ['Alpha Mod']), (second, None)]:
            row, duplicate = result['files']
            evidence, = result['impact']['providerEvidence']
            self.assertEqual(row, duplicate)
            self.assertEqual(row['origins'], origins)
            self.assertEqual(evidence['origins'], origins)
            self.assertNotIn('alternatives', row)
            self.assertNotIn('remainingOrigins', evidence)
        self.assertEqual(first['files'][0]['remainingOrigins'], [])
        self.assertIsNone(second['files'][0]['remainingOrigins'])

    def test_impact_orders_plugins_but_preserves_native_priority_and_input_order(self):
        names = self.pl.pluginNames()
        paths = ['Beta.esp', 'Alpha.esp', 'Beta.esp']

        def origins(path):
            return [path.split('.')[0] + ' Mod', 'Zulu', 'Other']

        with patch.object(self.pl, 'pluginNames', return_value=names[::-1]), \
                patch.object(self.o, 'getFileOrigins', side_effect=origins):
            result = self.post['/mods/preview'](dict(
                mods=['Beta Mod', 'Alpha Mod'], active=False, paths=paths))
        evidence = result['impact']['providerEvidence']
        self.assertEqual([r['path'] for r in evidence], ['Alpha.esp', 'Beta.esp'])
        self.assertEqual([r['path'] for r in result['files']], paths)
        for row in evidence:
            self.assertEqual(row['origins'], origins(row['path']))
            self.assertEqual(row['alternatives'], ['Zulu', 'Other'])

    def test_compatibility_views_share_values_but_preserve_response_contracts(self):
        self.assertEqual(self.get['/session']({})['capabilities']['profiles'],
                         self.get['/profiles/capabilities']({}))
        self.assertEqual(self.turns, 0)
        name = 'Alpha Mod'
        card = self.get['/mod']({'name': name})
        removal = self.post['/mods/preview'](dict(action='remove', mod=name))['card']
        for key in ('mod', 'path', 'version', 'nexusId', 'gameName', 'categories',
                    'installationFile', 'priority', 'active', 'installProvenanceStatus'):
            self.assertEqual(card[key], removal[key], key)
        self.assertEqual(card['comments'], removal['notes'])
        self.assertNotIn('archiveOnDisk', card)
        self.assertNotIn('isSeparator', removal)
        for path in ('meshes/shared.nif', 'absent.file'):
            single = self.get['/origins'](dict(path=path))
            batch = self.post['/vfs/lookup'](dict(paths=[path], fields=['origins']))
            self.assertEqual(single['origins'], batch['files'][0]['origins'])
            self.assertNotIn('winner', single)

    def test_mod_selection_keeps_order_and_skips_unrequested_model_calls(self):
        mods, ml = self.get['/mods'], self.o.modList()
        original = mods({})
        self.assertEqual(self.get['/session']({})['capabilities']['modListFields'],
                         ['active', 'essential', 'mod', 'priority', 'version'])
        self.assertTrue(all('version' not in row for row in original['mods']))
        names = [row['mod'] for row in original['mods']][:2]
        query = {'name': [names[1], names[0], names[1]], 'fields': ['mod']}
        with patch.object(ml, 'state', wraps=ml.state) as state, \
                patch.object(ml, 'getMod', wraps=ml.getMod) as detail, \
                patch.object(ml, 'priority', wraps=ml.priority) as priority:
            self.assertEqual(mods(query), dict(count=2, mods=[dict(mod=n) for n in names]))
            state.assert_not_called()
            detail.assert_not_called()
            priority.assert_not_called()
            rows = mods(dict(query, fields='active, version'))['mods']
            self.assertEqual(state.call_count, 2)
            self.assertEqual(detail.call_count, 2)
            priority.assert_not_called()
        full = self.get['/snapshot']({})['mods'][:2]
        self.assertEqual(rows, [{k: row[k] for k in ('mod', 'active', 'version')} for row in full])
        for bad in ({'name': 'absent'}, {'name': []}, {'fields': 'activation'},
                    {'fields': ''}, {'expectedProfile': 'not-current'}):
            with self.subTest(request=bad), self.assertRaises(ValueError):
                mods(bad)

    def test_combined_reads_and_previews(self):
        combined = self.get['/vfs']({'kind': 'both'})
        self.assertIn('meshes', combined['dirs'])
        self.assertTrue(combined['files'])
        self.assertEqual(self.turns, 1)
        with patch.object(self.pl, 'masters', side_effect=AssertionError), patch.object(
                self.pl, 'loadOrder', side_effect=AssertionError):
            rows = self.get['/plugins']({'name': ['Alpha.esp', 'Beta.esp'], 'fields': 'active'})['plugins']
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(set(r) == {'active', 'plugin'} for r in rows))
        for route, query in [('/plugins', {'fields':'typo'}), ('/vfs', {'kind':'typo'})]:
            with self.assertRaises(ValueError):
                self.get[route](query)
        self.svc.guard.refusal = lambda *_: None
        preview = self.post['/mods/preview']
        self.pl._masters['Gamma.esl'] = ['Alpha.esp']
        with patch.object(self.o.modList(), 'setActive', side_effect=AssertionError):
            result = preview(dict(mods=['Alpha Mod', 'Beta Mod'], active=False, paths=['meshes/shared.nif']))
            self.assertEqual(result['files'][0]['remainingOrigins'], [])
            self.assertIn('Gamma.esl', result['impact']['affected'])
            with patch.object(self.o, 'getFileOrigins', return_value=['Alpha Mod', 'Beta Mod']):
                result = preview(dict(mods=['Alpha Mod', 'Beta Mod'], active=False))
                self.assertEqual(result['impact']['providerEvidence'][0]['alternatives'], [])
                self.assertNotIn('Gamma.esl', result['impact']['conditional'])
            self.assertTrue(preview(dict(mod='Delta Mod', active=True))['activationUncertain'])
            removed = preview(dict(action='remove', mod='Alpha Mod', withArchive=True))
            self.assertIn('archive-unavailable', removed['reversal']['reasons'])
            self.assertFalse(removed['applied'])
        run = self.post['/run/preview']
        with patch.object(self.o, 'startApplication', side_effect=AssertionError):
            self.assertTrue(run(dict(binary='LOOT'))['mayInheritArguments'])
            self.assertEqual(run(dict(binary='tools/x.exe'))['mode'], 'path')
            with self.assertRaises(ValueError):
                run(dict(binary='LOOT', args=[], argv=[]))
            self.svc.guard.refusal = lambda *_: {'busy': True}
            self.assertTrue(run(dict(binary='LOOT'))['blocked']['busy'])

    @unittest.skipUnless(QSettings, 'Qt required')
    def test_registered_launch(self):
        from plugin_mo2aibridge import programs
        root = Path(self.o.profilePath())
        ini = root / 'ModOrganizer.ini'
        binary = (root / 'Tool.exe').as_posix()
        ini.write_text('[customExecutables]\nsize=1\n1\\title=Tool\n1\\hide=true\n'
                       '1\\arguments=-auto\n1\\binary=' + binary + '\n', encoding='utf8')
        with patch.object(programs, 'data_path', return_value=str(root)):
            row, = self.get['/programs']({})['programs']
            self.assertTrue(row['hidden'])
            preview = self.post['/run/preview']
            self.assertEqual(preview(dict(binary='Tool'))['effectiveArguments'], '-auto')
            self.assertIsNone(preview(dict(binary='tool'))['program'])
            self.assertEqual(preview(dict(binary='Tool', argv=['a b']))['effectiveArguments'], '"a b"')
            self.assertEqual(preview(dict(binary=binary))['effectiveArguments'], '')

    @unittest.skipUnless(QSettings, 'Qt required')
    def test_program_menu_selection_is_read_only_and_unambiguous(self):
        from PyQt6.QtWidgets import QApplication, QComboBox, QMainWindow
        from plugin_mo2aibridge import programs
        app = QApplication.instance() or QApplication([])
        window = QMainWindow()
        combo = QComboBox(window)
        combo.setObjectName('executablesListBox')
        combo.addItems(['Edit...', 'One', 'Two'])
        get = self.get['/programs']
        root = Path(self.o.profilePath())
        (root / 'ModOrganizer.ini').write_text(
            '[customExecutables]\nsize=3\n1\\title=One\n2\\title=Two\n3\\title=Hidden\n3\\hide=true\n',
            encoding='utf8')
        with patch.object(programs, 'data_path', return_value=str(root)):
            for index, expected in ((1, 'One'), (2, 'Two'), (0, None), (-1, None)):
                combo.setCurrentIndex(index)
                data = get({})
                self.assertTrue(data['menuMatches'])
                self.assertEqual(data['selectedProgram'], expected)
                self.assertEqual(combo.currentIndex(), index)
            combo.addItems(['One', 'Hidden', 'Other'])
            for index in (1, 3, 4, 5):
                combo.setCurrentIndex(index)
                self.assertIsNone(get({})['selectedProgram'])
            combo.setCurrentIndex(2)
            data = get({})
            self.assertFalse(data['menuMatches'])
            self.assertEqual(data['selectedProgram'], 'Two')
            combo.clear()
            combo.addItems(['Edit...', '(No executables)'])
            combo.setCurrentIndex(1)
            self.assertIsNone(get({})['selectedProgram'])
            combo.setObjectName('somethingElse')
            self.assertIsNone(get({})['selectedProgram'])
        self.assertIn(window, app.topLevelWidgets())

    def test_program_edits_require_ack_and_validate_fields(self):
        from plugin_mo2aibridge.programs import parse_edit
        edit = self.post['/programs/edit']
        self.assertFalse(edit(dict(action='remove', title='Tool'))['applied'])
        self.assertEqual(parse_edit(dict(action='rename', title='Old', newTitle='New')),
                         ('rename', 'Old', {'title': 'New'}))
        for args in [dict(action='rename'), dict(action='rename', newTitle='tool'),
                     dict(action='rename', newTitle='a/b'), dict(action='rename', newTitle='New', fields={'hidden': True}),
                     dict(action='add', fields={}), dict(action='remove', fields={'hidden': True}),
                     dict(action='update', fields={'hidden': 1}), dict(action='update', fields={'foo': 'x'}),
                     dict(action='update', fields={'binary': '../x.exe'}),
                     dict(action='update', fields={'arguments': 'a\nb'})]:
            with self.assertRaises(ValueError):
                parse_edit(dict(args, title='Tool'))
        self.assertEqual(parse_edit(dict(title='Tool', action='update', fields={'arguments': ''})),
                         ('update', 'Tool', {'arguments': ''}))

    @unittest.skipUnless(QSettings, 'Qt required')
    def test_rename_checks_all_profiles_and_rolls_back_rejected_editor(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock
        from plugin_mo2aibridge.programs import _commit_rename, _profile_values
        with TemporaryDirectory() as root:
            profiles = []
            for name in ('A', 'B'):
                path = Path(root, name, 'settings.ini')
                path.parent.mkdir()
                settings = QSettings(str(path), QSettings.Format.IniFormat)
                settings.setValue('custom_overwrites/Old', name)
                settings.setValue('forced_libraries/Old/1/library', name + '.dll')
                settings.sync()
                profiles.append((settings, _profile_values(settings, 'Old')))
            active = str(Path(root, 'A'))
            button, dialog = Mock(), Mock()
            settings.setValue('custom_overwrites/New', 'occupied')
            settings.sync()
            with self.assertRaises(ValueError):
                _commit_rename(button, dialog, active, 'Old', 'New')
            button.click.assert_not_called()
            settings.remove('custom_overwrites/New')
            settings.sync()
            for accepted in (False, True):
                dialog.result.return_value = accepted
                _commit_rename(button, dialog, active, 'Old', 'New')
                for profile, original in profiles:
                    self.assertEqual(_profile_values(profile, 'Old'), {} if accepted else original)
                    self.assertEqual(_profile_values(profile, 'New'), original if accepted else {})

    def test_single_plugin_fields_match_full_rows_without_extra_native_queries(self):
        read = self.get['/plugins']
        full = read({})['plugins']
        for field in full[0]:
            with self.subTest(field=field):
                rows = read(dict(fields=[field]))['plugins']
                self.assertEqual({r['plugin']: r[field] for r in rows},
                                 {r['plugin']: r[field] for r in full})
        with patch.object(self.o, 'gameFeatures', wraps=self.o.gameFeatures) as features, \
                patch.object(self.pl, 'isMasterFlagged', wraps=self.pl.isMasterFlagged) as masters, \
                patch.object(self.pl, 'isLightFlagged', wraps=self.pl.isLightFlagged) as lights, \
                patch.object(self.pl, 'hasLightExtension', wraps=self.pl.hasLightExtension) as extensions:
            read(dict(fields='extension'))
            masters.assert_not_called()
            read(dict(fields='mo2MasterFlagged', name=full[0]['plugin']))
            masters.assert_called_once_with(full[0]['plugin'])
            features.assert_not_called()
            lights.assert_not_called()
            extensions.assert_not_called()

    def test_one_plugin_uses_the_same_fields_but_only_classifies_that_row(self):
        expected = self.get['/plugins']({})['plugins']
        with patch.object(self.pl, 'masters', wraps=self.pl.masters) as masters:
            for row in expected:
                name = row['plugin']
                self.assertEqual(row, self.get['/plugins']({'name': [name]})['plugins'][0])
                masters.assert_called_once_with(name)
                masters.reset_mock()
        for name in ('', 'alpha.esp', 'Delta.esp'):
            with self.assertRaises(ValueError):
                self.get['/plugins']({'name': name})

    def test_links_and_diagnostics_need_no_classification_or_mod_inventory(self):
        self.pl._masters.update({'Alpha.esp': ['GAMMA.esl', 'Beta.esp', 'Gone.esm'],
                                 'Gamma.esl': ['Alpha.esp']})
        with patch.object(self.pl, 'priority', side_effect=AssertionError), \
                patch.object(self.pl, 'hasNoRecords', side_effect=AssertionError), \
                patch.object(self.o.modList(), 'allModsByProfilePriority', side_effect=AssertionError):
            report = self.get['/diagnostics']({})
            graph = self.get['/dependencies']({'mod': 'Alpha Mod'})
        self.assertEqual(self.turns, 2)
        self.assertEqual([i['type'] for i in report['issues']],
                         ['lateMaster', 'inactiveMaster', 'missingMaster'])
        self.assertEqual(graph['sourcePlugins'], ['Alpha.esp'])
        self.assertEqual(graph['affected'], ['Alpha.esp', 'Gamma.esl'])
        self.assertFalse(graph['remainingActive'])
        self.assertEqual(graph['edges'][0]['masterMod'], 'Gamma Mod')
        self.assertIsNone(graph['edges'][2]['masterMod'])
        self.assertEqual(graph['edges'], self.get['/dependencies']({})['edges'])

    def test_snapshot_one_native_turn_and_diff_never_reads_mo2(self):
        before = self.get['/snapshot']({})
        self.assertEqual(self.turns, 1)
        self.assertEqual(before['plugins'], self.get['/plugins']({})['plugins'])
        basic = self.get['/mods']({})['mods']
        self.assertEqual(before['mods'], [dict(row, version=self.get['/mod'](
                         {'name': row['mod']})['version']) for row in basic])
        after = deepcopy(before)
        after['profile'] = 'Second'
        after['mods'].pop()
        after['plugins'][0]['active'] = False
        after['plugins'].append(dict(after['plugins'][0], plugin='New.esp'))
        with patch.object(self.o, 'profile', side_effect=AssertionError):
            compare = self.post['/snapshot/diff']
            self.assertEqual(compare(dict(before=before, after=before))['mods'], [])
            diff = compare(dict(before=before, after=after))
            self.assertTrue(diff['sameInstance'])
            self.assertEqual(diff['afterProfile'], 'Second')
            self.assertIsNone(diff['mods'][0]['after'])
            self.assertEqual(len(diff['plugins']), 2)
            self.assertIsNone(diff['plugins'][1]['before'])
            for bad in (None, {}, dict(before, schema=True), dict(before, profile=''),
                        dict(before, instanceId=None), dict(before, plugins=before['plugins'] * 2)):
                with self.assertRaises(ValueError):
                    compare(dict(before=before, after=bad))

    def test_overlapping_write_and_profile_change_invalidate_evidence(self):
        def changed(name):
            self.svc.ctx.mutations.acquire('test', 'boot').release()
            return []
        for path in ('/diagnostics', '/dependencies', '/snapshot'):
            with patch.object(self.pl, 'masters', side_effect=changed), self.assertRaises(ValueError):
                self.get[path]({})
            with self.assertRaises(ValueError):
                self.get[path]({'expectedProfile': ['Other']})
        def switch(name):
            self.o._profile = 'Second'
            return []
        with patch.object(self.pl, 'masters', side_effect=switch), self.assertRaises(ValueError):
            self.get['/plugins']({'name': 'Alpha.esp'})

    def test_inventory_is_off_qt_and_needs_neither_conflict_probes_nor_card(self):
        query = dict(name='Alpha Mod')
        walk = os.walk
        def check(*args, **kwargs):
            self.assertFalse(self.in_qt)
            return walk(*args, **kwargs)
        with patch.object(os, 'walk', side_effect=check), \
                patch.object(self.o, 'getFileOrigins', side_effect=AssertionError), \
                patch.object(self.svc.reader, 'mod', side_effect=AssertionError) as card:
            page = self.get['/mod/files'](dict(query, limit='2'))
            tail = self.get['/mod/files'](dict(query, offset='2'))
            card.assert_not_called()
            self.assertTrue(page['complete'] and page['more'])
            self.assertFalse(tail['more'])
        full = self.get['/analyze'](dict(query, conflicts='0'))
        self.assertEqual(page['total'], full['files'])
        self.assertEqual(page['files'] + tail['files'], [p.replace(os.sep, '/') for p in full['sample']])
        for args in (dict(offset='-1'), dict(limit='0'), dict(name='absent'), dict(expectedProfile='X')):
            with self.assertRaises(ValueError):
                self.get['/mod/files'](dict(query, **args))

    def test_mod_card_reuses_initial_identity_and_keeps_the_final_check(self):
        ml = self.o.modList()
        with patch.object(ml, 'getMod', wraps=ml.getMod) as lookup, \
                patch.object(ml, 'state', wraps=ml.state) as state:
            card = self.get['/mod'](dict(name='Alpha Mod'))
        self.assertEqual((lookup.call_count, state.call_count), (2, 2))
        before = card['snapshot']['observations']['before']['target']
        for key in ('priority', 'path', 'active', 'essential'):
            self.assertEqual(card[key], before[key])

    def test_inventory_page_feeds_targeted_analysis_without_resolution_or_second_walk(self):
        page = self.get['/mod/files'](dict(name='Alpha Mod'))
        body = dict(name=page['mod'], paths=page['files'], expectedProfile=page['profile'])
        with patch.object(os, 'walk', side_effect=AssertionError), \
                patch.object(self.o, 'resolvePath', side_effect=AssertionError) as resolve:
            report = self.post['/analyze/paths'](body)
            resolve.assert_not_called()
        self.assertTrue(report['complete'])
        self.assertTrue(all(row['looseMember'] for row in report['files']))
        lookup = self.post['/vfs/lookup'](body)
        for key in ('path', 'winner', 'origins'):
            self.assertEqual([row[key] for row in report['files']],
                             [row[key] for row in lookup['files']])
        self.o._profile = 'Second'
        with self.assertRaises(ValueError):
            self.post['/analyze/paths'](body)

    def test_disabled_mod_does_not_lose_a_conflict_between_other_providers(self):
        path = 'meshes/shared.nif'
        name = 'Delta Mod'
        point = self.post['/analyze/paths'](dict(name=name, paths=[path]))['files'][0]
        self.assertTrue(point['looseMember'])
        self.assertFalse(point['provider'])
        self.assertEqual(point['origins'], ['Beta Mod', 'Alpha Mod'])
        conflicts = self.get['/analyze'](dict(name=name))['conflicts']
        self.assertTrue(conflicts['complete'])
        self.assertEqual((conflicts['contested'], conflicts['losesCount'], conflicts['winsCount']),
                         (0, 0, 0))

    def test_conflicts_yield_between_batches_and_preserve_legacy_slice_counts(self):
        paths = [f'{n}.txt' for n in range(601)]
        def walk(root, **kwargs):
            self.assertFalse(self.in_qt)
            return [(root, [], paths)]
        turns = set()
        def origins(path):
            self.assertTrue(self.in_qt)
            turns.add(self.turns)
            return ['Alpha Mod', 'Beta Mod']
        with patch.object(os, 'walk', side_effect=walk), patch.object(self.o, 'getFileOrigins', side_effect=origins):
            report = self.get['/analyze'](dict(name='Alpha Mod', limit='-1'))
        self.assertTrue(report['complete'])
        self.assertGreater(len(turns), 1)
        self.assertEqual(report['sample'], sorted(paths)[:-1])
        conflicts = report['conflicts']
        self.assertEqual(conflicts['winsCount'], len(paths))
        self.assertEqual([row['file'] for row in conflicts['wins']], paths[:-1])

    def test_conflict_collection_stops_at_a_changed_boundary_even_if_profile_returns(self):
        paths = [f'{n}.txt' for n in range(601)]
        for change in ('profile', 'write'):
            with self.subTest(change=change):
                first_turn = None

                def origins(path):
                    nonlocal first_turn
                    if first_turn is None:
                        first_turn = self.turns
                    self.assertEqual(self.turns, first_turn)
                    return ['Alpha Mod']

                def dispatch(fn, **kwargs):
                    if first_turn is not None and self.turns == first_turn:
                        if change == 'profile':
                            self.o._profile = 'Second'
                        else:
                            self.svc.ctx.mutations.acquire('test', 'boot').release()
                    try:
                        return self.qt(fn, **kwargs)
                    finally:
                        self.o._profile = 'Claude'

                with patch.object(self.svc.reader, 'run_main', side_effect=dispatch), \
                        patch.object(os, 'walk', side_effect=lambda root, **kw: [(root, [], paths)]), \
                        patch.object(self.o, 'getFileOrigins', side_effect=origins) as lookup:
                    result = self.get['/analyze']({'name': 'Alpha Mod'})
                self.assertTrue(result['inventoryComplete'])
                self.assertTrue(result['partial'])
                self.assertEqual(result['snapshot']['state'], 'diverged')
                self.assertIn('collectionInterrupted', result['snapshot']['observations'])
                self.assertFalse(result['conflicts']['complete'])
                self.assertEqual(result['conflicts']['attempted'], lookup.call_count)
                self.assertTrue(0 < lookup.call_count < len(paths))

    @unittest.skipUnless(QSettings, 'Qt is required for saved profile flags')
    def test_read_profile_distinguishes_native_flags_from_saved_and_unknown(self):
        details = self.get['/profile']
        self.assertEqual(details({}), dict(profile='Claude', current=True, source='MO2',
                                           localSettings=False, localSaves=False))
        path = Path(self.fx.path('profiles', 'Second', 'settings.ini'))
        self.assertIsNone(details({'name': 'Second'})['localSettings'])
        self.assertFalse(path.exists())
        path.write_bytes(b'[General]\nLocalSaves=true\nLocalSettings=broken\n')
        before = path.read_bytes()
        saved = details({'name': ['Second']})
        self.assertEqual(saved, dict(profile='Second', current=False, source='settings.ini',
                                     localSettings=None, localSaves=True))
        self.assertEqual(path.read_bytes(), before)
        for name in ('../profile', 'absent'):
            with self.assertRaises(ValueError):
                details({'name': name})

        def changed(path):
            self.svc.ctx.mutations.acquire('test', 'boot').release()
            raise FileNotFoundError

        with patch.object(services.profiles, 'profile_settings', side_effect=changed), \
                self.assertRaisesRegex(ValueError, 'state changed'):
            details({'name': 'Second'})

    @unittest.skipUnless(QSettings, 'Qt is required for saved profile flags')
    def test_clone_verifies_flags_with_the_same_reader_as_profile(self):
        root = Path(self.fx.path('profiles'))
        source = root / 'Second' / 'settings.ini'
        initial = b'[General]\nLocalSaves=true\nLocalSettings=true\n'
        source.write_bytes(initial)
        self.svc.profileops.clone_native = lambda old, new, *_: shutil.copytree(root / old, root / new)
        body = dict(profile='Second', newName='Copy', localSaves=False,
                    iUnderstandTheRisk=services.DANGER_VALUE)
        with patch.object(self.svc.guard, 'refusal', return_value=None):
            created = self.post['/profiles/clone'](body)
        self.assertTrue(created['applied'], created)
        self.assertEqual(source.read_bytes(), initial)
        self.assertIn('Copy', self.get['/profiles']({})['profiles'])
        copy = self.get['/profile']({'name': 'Copy'})
        self.assertFalse(copy['localSaves'])
        self.assertTrue(copy['localSettings'])
        self.assertFalse(copy['current'])

    def test_overwrite_only_reports_under_the_configured_root(self):
        root = Path(self.o.overwritePath())
        (root / 'out').mkdir()
        (root / 'out' / 'test.txt').write_text('123')
        result = self.get['/overwrite']({})
        self.assertEqual([(r['path'], r['bytes']) for r in result['files']], [('out/test.txt', 3)])
        self.assertTrue(result['complete'])
        with patch.object(self.o, 'overwritePath', return_value=''), self.assertRaises(ValueError):
            self.get['/overwrite']({})

    def fomod_archive(self, xml):
        archive = Path(self.o.downloadsPath()) / 'Example.zip'
        with ZipFile(archive, 'w') as source:
            source.writestr('Wrapper/FoMoD/ModuleConfig.xml', xml)
            source.writestr('Wrapper/Core/Base.txt', 'base')
            source.writestr('Wrapper/Optional/VR.txt', 'vr')
        return dict(archive=str(archive), archiveSha256=hashlib.sha256(archive.read_bytes()).hexdigest())

    @unittest.skipUnless(fake_mo2.seven_zip(), '7-Zip required')
    def test_fomod_inspect_validate_and_plan_are_independent(self):
        args = self.fomod_archive("""
        <config><moduleDependencies><fileDependency file="ALPHA.esp" state="Active"/></moduleDependencies>
        <requiredInstallFiles><folder source="Core" destination=""/></requiredInstallFiles>
        <installSteps order="Explicit"><installStep name="Game"><optionalFileGroups>
        <group name="Edition" type="SelectExactlyOne"><plugins>
        <plugin name="VR"><description>Virtual reality</description>
        <conditionFlags><flag name="Game">VR</flag></conditionFlags>
        <typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
        <plugin name="SE"><conditionFlags><flag name="Game">SE</flag></conditionFlags>
        <typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
        </plugins></group></optionalFileGroups></installStep>
        <installStep name="Extras"><visible><flagDependency flag="Game" value="VR"/></visible>
        <optionalFileGroups><group name="Patch" type="SelectAny"><plugins>
        <plugin name="UI"><files><file source="Optional/VR.txt" destination="UI.txt"/></files>
        <typeDescriptor><type name="Recommended"/></typeDescriptor></plugin>
        </plugins></group></optionalFileGroups></installStep></installSteps></config>""")
        validate, plan = self.post['/fomod/validate'], self.post['/fomod/plan']
        vr = dict(args, options=['0.0.0', '1.0.0'])
        with patch.object(self.pl, 'masters', side_effect=AssertionError), \
                patch.object(self.pl, 'state', wraps=self.pl.state) as states, \
                patch.object(services.fomod, 'mappings', side_effect=AssertionError):
            info = self.get['/fomod/options']({'archive': [args['archive']]})
            self.assertNotIn('members', info)
            self.assertEqual(info['archiveSha256'], args['archiveSha256'])
            self.assertEqual(info['configs'][0]['observedPlugins'], {'ALPHA.esp': 'Active'})
            self.assertEqual({call.args[0] for call in states.call_args_list}, {'Alpha.esp'})
            self.assertIsNone(info['configs'][0]['groups'][1]['visible'])
            assessed = validate(vr)
            self.assertTrue(assessed['valid'], assessed)
            self.assertNotIn('files', assessed)
            self.assertTrue(assessed['config']['groups'][1]['visible'])
            self.assertTrue(assessed['config']['groups'][1]['options'][0]['selected'])
            self.assertEqual(validate(dict(args, options=[]))['problems'][0], 'group:0.0')
            hidden = validate(dict(args, options=['0.0.1', '1.0.0']))
            self.assertIn('hidden-or-unknown:1.0.0', hidden['problems'])
            self.assertFalse(hidden['valid'])
        selected = plan(vr)
        self.assertEqual(plan(assessed), selected)
        with self.assertRaises(ValueError):
            plan(dict(assessed, selection=dict(assessed['selection'], config='different.xml')))
        with self.assertRaises(ValueError):
            plan(dict(assessed, profile='Second'))
        self.assertFalse(plan(dict(hidden, valid=True, problems=[]))['resolved'])
        self.assertEqual(selected['selection'], assessed['selection'])
        self.assertTrue(selected['resolved'])
        self.assertEqual(selected['files'], [
            dict(source='Wrapper/Core/Base.txt', destination='Base.txt'),
            dict(source='Wrapper/Optional/VR.txt', destination='UI.txt')])
        self.assertEqual(self.o.refreshed, 0)
        for body in (dict(args, options=['0', '0']), dict(args, options=[True]),
                     dict(vr, archiveSha256='0' * 64), dict(vr, expectedProfile='Second')):
            with self.assertRaises(ValueError):
                plan(body)

    @unittest.skipUnless(fake_mo2.seven_zip(), '7-Zip required')
    def test_fomod_does_not_treat_ignored_sections_or_invalid_flags_as_a_complete_plan(self):
        required = '<requiredInstallFiles><file source="Core/Base.txt"/></requiredInstallFiles>'
        malformed = ('<installSteps><installStep><optionalFileGroups><group type="SelectAny">'
                     '<plugins><plugin><typeDescriptor><type name="Optional"/></typeDescriptor>'
                     '<files><file source="Optional/VR.txt" alwaysInstall="maybe"/></files>'
                     '</plugin></plugins></group></optionalFileGroups></installStep></installSteps>')
        for extra, code in (('<optionalFileGroups/>', 'unsupported-or-duplicate-section'),
                            (required, 'unsupported-or-duplicate-section'),
                            (malformed, 'unknown-install-flag')):
            with self.subTest(extra=extra):
                args = self.fomod_archive('<config>' + required + extra + '</config>')
                reply = self.post['/fomod/plan'](dict(args, options=[]))
                self.assertFalse(reply['resolved'])
                self.assertEqual(reply['files'], [])
                self.assertIn(code, reply['problems'][0])

    @unittest.skipUnless(fake_mo2.seven_zip(), '7-Zip required')
    def test_valid_fomod_choices_do_not_guarantee_valid_file_layout(self):
        args = self.fomod_archive('<config><requiredInstallFiles><file source="Missing.bin"/>'
                                  '</requiredInstallFiles></config>')
        args['options'] = []
        self.assertTrue(self.post['/fomod/validate'](args)['valid'])
        plan = self.post['/fomod/plan'](args)
        self.assertFalse(plan['resolved'])
        self.assertFalse(plan['files'])
        self.assertIn('Missing source: Missing.bin', plan['problems'])

    @unittest.skipUnless(fake_mo2.seven_zip(), '7-Zip required')
    def test_fomod_missing_matches_native_policy_and_rechecks_it(self):
        args = self.fomod_archive("""<config>
          <moduleDependencies><fileDependency file="Other.esp" state="Missing"/></moduleDependencies>
          <requiredInstallFiles><file source="Core/Base.txt"/></requiredInstallFiles>
        </config>""")
        body = dict(args, options=[])
        with patch.object(self.o, 'isPluginEnabled', create=True, return_value=True) as enabled, \
                patch.object(self.o, 'pluginSetting', create=True, return_value=False) as setting:
            opt, = self.get['/fomod/options'](args)['configs']
            self.assertEqual(opt['observedPlugins'], {'Other.esp': 'Missing'})
            enabled.assert_called_with('Fomod Installer')
            setting.assert_called_with('Fomod Installer', 'see_disabled_mods')
            checked = self.post['/fomod/validate'](body)
            self.assertTrue(checked['valid'])
            self.assertTrue(self.post['/fomod/plan'](checked)['resolved'])
            for value in (True, None, 'unavailable'):
                setting.return_value = value
                self.assertFalse(self.post['/fomod/plan'](checked)['resolved'])
            setting.side_effect = [False, True]
            with self.assertRaisesRegex(ValueError, 'state changed'):
                self.post['/fomod/validate'](body)
            enabled.return_value = False
            self.assertFalse(self.post['/fomod/validate'](body)['valid'])

    def test_fomod_missing_requires_unambiguous_plugin_state(self):
        from plugin_mo2aibridge.fomod import observed_plugins
        refs = {name.casefold(): name for name in ('Alpha.esp', 'X.ESL', 'Y.esm', 'Z.esp',
                                                   'dir/X.esp', '../X.esm', 'X.dll', 'CON.esp')}
        with patch.object(self.o, 'isPluginEnabled', create=True, return_value=True), \
                patch.object(self.o, 'pluginSetting', create=True, return_value=False), \
                patch.object(self.pl, 'pluginNames', return_value=['Alpha.esp', 'ALPHA.esp']), \
                patch.object(self.pl, 'state', wraps=self.pl.state) as state:
            result = observed_plugins(self.o, refs)
            self.assertEqual(result, {'alpha.esp': None, 'x.esl': 'Missing',
                                      'y.esm': 'Missing', 'z.esp': 'Missing'})
            self.assertEqual([c.args[0] for c in state.call_args_list], ['Alpha.esp', 'X.ESL', 'Y.esm', 'Z.esp'])
            state.side_effect = [fake_mo2.PluginState.ACTIVE, fake_mo2.PluginState.INACTIVE,
                                 RuntimeError(), False]
            self.assertEqual(observed_plugins(self.o, refs), {'alpha.esp': None})

    @unittest.skipUnless(fake_mo2.seven_zip(), '7-Zip required')
    def test_fomod_activity_is_rechecked_without_inventing_missing_file_evidence(self):
        args = self.fomod_archive('<config><moduleDependencies>'
                                  '<fileDependency file="Alpha.esp" state="Active"/>'
                                  '<fileDependency file="Unseen.esp" state="Missing"/>'
                                  '</moduleDependencies></config>')
        args['options'] = []
        assessed = self.post['/fomod/validate'](args)
        self.assertFalse(assessed['valid'])
        self.assertIsNone(assessed['observedPlugins']['Unseen.esp'])
        with patch.object(self.pl, 'state', side_effect=[fake_mo2.PluginState.ACTIVE,
                                                        fake_mo2.PluginState.INACTIVE]), \
                self.assertRaisesRegex(ValueError, 'state changed'):
            self.post['/fomod/validate'](args)

    @unittest.skipUnless(fake_mo2.seven_zip(), '7-Zip required')
    def test_fomod_reuses_static_archive_only_and_rechecks_the_live_choice(self):
        xml = ('<config><moduleDependencies><fileDependency file="Alpha.esp" state="Active"/>'
               '</moduleDependencies><requiredInstallFiles><file source="Core/Base.txt"/>'
               '</requiredInstallFiles></config>')
        args = self.fomod_archive(xml)
        arch = self.svc.fomod.archives
        with patch.object(arch, 'members', wraps=arch.members) as listing, \
                patch.object(arch, 'extract_members', wraps=arch.extract_members) as extract:
            self.get['/fomod/options'](args)
            validated = self.post['/fomod/validate'](dict(args, options=[]))
            self.assertTrue(validated['valid'])
            with patch.object(self.pl, 'state', return_value=fake_mo2.PluginState.INACTIVE):
                plan = self.post['/fomod/plan'](validated)
                self.assertFalse(plan['resolved'])
                self.assertIn('module-dependencies', plan['problems'])
            self.assertTrue(self.post['/fomod/plan'](validated)['resolved'])
            self.assertEqual((listing.call_count, extract.call_count), (1, 1))
            replacement = self.fomod_archive(xml.replace('Core/Base.txt', 'Optional/VR.txt'))
            with self.assertRaises(ValueError):
                self.post['/fomod/plan'](validated)
            current = self.post['/fomod/plan'](dict(replacement, options=[]))
            self.assertEqual(current['files'][0]['source'], 'Wrapper/Optional/VR.txt')
            self.assertEqual((listing.call_count, extract.call_count), (2, 2))

    @unittest.skipUnless(fake_mo2.seven_zip(), '7-Zip required')
    def test_fomod_xml_size_checked_before_extracting(self):
        args = self.fomod_archive('x' * (services.fomod.CONFIG_LIMIT + 1))
        with patch.object(self.svc.fomod.archives, 'extract_members', side_effect=AssertionError), \
                self.assertRaisesRegex(ValueError, 'ModuleConfig size'):
            self.get['/fomod/options'](args)

    @staticmethod
    def _pe_fixture(library, flags, machine=0x8664):
        # A data-only PE fixture with one ordinary import directory.
        data = bytearray(1024)
        data[:2] = b'MZ'
        struct.pack_into('<I', data, 60, 64)
        struct.pack_into('<4sHH12xHH', data, 64, b'PE\x00\x00', machine, 1, 240, flags)
        struct.pack_into('<H', data, 88, 0x20b)
        struct.pack_into('<I8xII', data, 88 + 108, 16, 0x1000, 40)
        struct.pack_into('<III', data, 88 + 240 + 12, 0x1000, 512, 512)
        struct.pack_into('<I', data, 512 + 12, 0x1040)
        data[576:576+len(library)] = library.encode('ascii')
        return data

    def test_research_python_discovery_never_executes_candidates(self):
        jobs = services.research_jobs
        runtime = jobs.research_python

        def candidate(name, library, *, machine=0x8664, flags=2):
            root = Path(self.fx.root) / name
            (root / 'Lib/encodings').mkdir(parents=True)
            (root / 'Lib/encodings/__init__.py').touch()
            (root / library).touch()
            path = root / 'python.exe'
            path.write_bytes(self._pe_fixture(library, flags, machine))
            return path.resolve()

        old = candidate('Old', 'python310.dll')
        valid = candidate('Example 3.11', 'python311.dll')
        newer = candidate('Пример 3.14', 'python314.dll')
        wrong = candidate('Win32', 'python312.dll', machine=0x14c)
        library = candidate('Library', 'python313.dll', flags=0x2000)
        alias = candidate('WindowsApps', 'python315.dll')
        partial = candidate('Incomplete', 'python316.dll')
        (partial.parent / 'python316.dll').unlink()
        untrusted = candidate('CWD', 'python319.dll')
        values = [None, [], False, 'python.exe', '../python.exe', 'py.exe',
                  str(untrusted.parent / 'run.cmd'), str(valid) + ' -c pass']
        values.extend(map(str, (old, wrong, library, alias, partial)))
        with patch.object(jobs.subprocess, 'Popen') as launch, \
                patch.object(runtime, '_candidates', return_value=values + [str(valid), str(newer)]) as scan:
            for value in values:
                with self.subTest(value=value):
                    self.assertIsNone(runtime.find(value))
            self.assertEqual(runtime.find(str(valid)), (11, valid))
            scan.assert_not_called()
            self.assertEqual(runtime.find(''), (14, newer))
            launch.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'DLL'):
            runtime.peinfo.headers(valid.read_bytes())

    def test_dll_headers_and_digest_use_the_same_verified_read(self):
        data = self._pe_fixture('Demo.dll', 0x2000)
        relative = 'SKSE/Plugins/Fixture.dll'
        path = Path(self.fx.mod_path('Alpha Mod')) / relative
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        self.o.refresh(True)
        inspect = self.get['/runtime/dll']
        vfs = services.reading.vfsverify
        with patch.object(vfs, '_open_shared_read', wraps=vfs._open_shared_read) as opened:
            result = inspect(dict(path=relative))
        self.assertTrue(result['complete'], result)
        row = result['files'][0]
        self.assertEqual(row['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(row['pe'], dict(architecture='x64', machine=0x8664, imports=['Demo.dll']))
        opened.assert_called_once()
        path.write_bytes(b'bad')
        self.assertIn('peError', inspect(dict(path=relative))['files'][0])
        with patch.object(services.reading.peinfo, 'MAX_BYTES', 2), \
                patch.object(vfs, '_open_shared_read', side_effect=AssertionError):
            self.assertEqual(inspect(dict(path=relative))['files'][0]['status'], 'byte-limit')
        with self.assertRaises(ValueError):
            inspect(dict(path=relative, expectedProfile='different'))

    def test_resolution_failure_keeps_provider_evidence_without_a_digest(self):
        with patch.object(self.o, 'resolvePath', side_effect=OSError('unavailable')):
            for route in ('/vfs/lookup', '/vfs/verify'):
                result = self.post[route](dict(paths=['meshes/shared.nif']))
                self.assertFalse(result['complete'])
                row = result['files'][0]
                self.assertEqual(row['status'], 'native-unavailable')
                self.assertEqual(row['winner'], 'Beta Mod')
                self.assertIsNone(row['sha256'])

    def test_mapping_without_hashes_preserves_native_order_and_duplicates(self):
        paths = ['meshes/shared.nif', 'absent.nif', r'meshes\shared.nif']
        with patch.object(services.reading.vfsverify, '_hash_file', side_effect=AssertionError), \
                patch.object(self.o, 'getFileOrigins', wraps=self.o.getFileOrigins) as origins:
            result = self.post['/vfs/lookup'](dict(paths=paths))
        self.assertEqual(self.turns, 1)
        self.assertEqual(origins.call_count, 2)
        self.assertTrue(result['complete'])
        first, missing, repeated = result['files']
        self.assertEqual(first, repeated)
        self.assertEqual(first['status'], 'loose-file')
        self.assertIsNone(first['sha256'])
        self.assertEqual(missing['status'], 'not-found')
        self.assertEqual(first['origins'], self.get['/origins']({'path': paths[0]})['origins'])
        self.assertEqual(first['real'], self.get['/resolve']({'path': paths[0]})['real'])
        verified = self.post['/vfs/verify'](dict(paths=paths))['files'][0]
        self.assertEqual(first, dict(verified, status='loose-file', sha256=None))
        for body in (dict(paths=['../x']), dict(paths=paths, expectedInstance='x')):
            with self.assertRaises(ValueError):
                self.post['/vfs/lookup'](body)


if __name__ == '__main__':
    unittest.main()

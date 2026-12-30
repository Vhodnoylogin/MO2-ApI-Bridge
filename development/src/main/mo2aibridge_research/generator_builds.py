"""BodySlide declarations and ParallaxGen checks against pinned physical layers."""
from collections import Counter, defaultdict
from hashlib import sha256
import re
import xml.etree.ElementTree as ET

from mo2_readers.bridge_vfs import _data_path
from .generator_inputs import BS, PG


def _declaration(value):
    """BodySlide sometimes doubles internal separators. Never strip a leading separator."""
    if not isinstance(value, str):
        raise ValueError('Missing declaration path')
    return _data_path(re.sub(r'[/\\]+', '/', value)).casefold()


def _xml(ev, source, *, alternative=False):
    path = source['path']
    raw = ev.read(path, alternative=alternative)
    if raw is None:
        return None
    try:
        if b'<!DOCTYPE' in raw.replace(b'\0', b'').upper():
            raise ValueError('DTD is not allowed')
        return ET.fromstring(raw)
    except (ET.ParseError, LookupError, ValueError) as exc:
        ev.issue(path, exc, alternative=alternative)
        if not alternative:
            ev.finding('bodyslide_invalid_xml', path, str(exc))
        return None


def _outputs(root):
    """A weighted set builds two meshes. Ignore neither case nor the output subfolder."""
    for slider in root.iter('SliderSet'):
        folder = (slider.findtext('OutputPath') or '').strip()
        file = slider.find('OutputFile')
        if file is None or not file.text or not folder:
            continue
        stem = (_declaration(folder.rstrip('/\\')) + '/' + _declaration(file.text.strip())).removesuffix('.nif')
        weights = file.get('GenWeights', 'false').casefold()
        if weights not in ('true', 'false', '1', '0'):
            raise ValueError('Unknown GenWeights')
        for suffix in (('_0', '_1') if weights in ('true', '1') else ('',)):
            yield stem + suffix + '.nif'


def bodyslide(ev, settings):
    outputs = defaultdict(list)
    projects, programs, configs = [], [], []
    for sources in (ev.files, ev.inactive):
        for key, providers in sources.items():
            if not (key.startswith(BS) and key.endswith(('.osp', '.exe', '/config.xml'))):
                continue
            for source in providers:
                info = dict(source=source['name'], path=source['path'], enabled=source['enabled'],
                            selected=source is providers[0] and sources is ev.files)
                if key.endswith('.exe'):
                    programs.append(info)
                    continue
                root = _xml(ev, source, alternative=not info['selected'])
                if root is None:
                    continue
                if key == BS + 'config.xml':
                    configs.append(dict(info, targetGame=root.findtext('TargetGame'),
                                        gameDataPath=root.findtext('GameDataPath'),
                                        outputDataPath=root.findtext('OutputDataPath')))
                    continue
                try:
                    names = sorted(set(_outputs(root)))
                except ValueError as exc:
                    ev.issue(source['path'], exc, alternative=not info['selected'])
                    continue
                projects.append(dict(info, outputs=names))
                for name in names:
                    if source['name'] not in outputs[name]:
                        outputs[name].append(source['name'])
    choices, conflicts = [], []
    selections = defaultdict(lambda: defaultdict(list))
    if BS + 'buildselection.xml' in ev.files:
        doc = ev.files[BS + 'buildselection.xml'][0]
        root = _xml(ev, doc)
        if root is not None:
            for position, item in enumerate(root.iter('OutputChoice'), 1):
                try:
                    raw = item.get('path')
                    key = _declaration(raw)
                    choice = item.get('choice')
                    if not choice:
                        raise ValueError('Missing OutputChoice choice')
                    choices.append(dict(path=key, raw=raw, choice=choice, source=doc['name'], position=position))
                    selections[key][choice].append(position)
                except ValueError as exc:
                    ev.issue(doc['path'], exc)
        for key, options in selections.items():
            if len(options) > 1:
                conflicts.append(dict(path=key, document=doc['path'], options=dict(options)))
                ev.finding('bodyslide_choice_conflict', key, 'Multiple declared choices: ' + ' | '.join(options))
    if programs:
        active = any(p['selected'] for p in programs)
        configured = any(c['selected'] and c['targetGame'] not in (None, '', '-1')
                         and c['gameDataPath'] for c in configs)
        if not active or not configured or not settings['bodySlidePrograms']:
            ev.finding('bodyslide_unconfigured', 'BodySlide',
                       f"Visible executable: {active}. Active data path configured: {configured}. "
                       f"Registered tools: {settings['bodySlidePrograms']}")
    return dict(programs=programs, configs=configs, choices=choices, projects=projects,
                uniqueChoices=len(selections), choiceConflicts=conflicts,
                outputs=dict(outputs), targets=[r for r in settings['targets'] if 'bodyslide' in r['tool'].casefold()])


MESH_LIMIT = 256 * 1024**2


def mesh_provider(layer, crc, *, archive=None, relation=None):
    """Identify a physical source independently of an archive's predicted load order."""
    priority = layer.get('priority')
    info = dict(source=layer.get('name'), layer=layer.get('kind'), priority=priority,
                enabled=True if priority is not None else layer.get('enabled'), crc32=crc)
    if archive is not None:
        info['archive'] = archive
    if relation is not None:
        info['relation'] = relation
    return info


def alternative_relation(provider, *, archive=False):
    if provider['enabled'] is False:
        return 'disabled'
    if provider['enabled'] is None:
        return 'unlisted'
    return 'overriddenArchive' if archive else 'overridden'


def _mesh_sources(ev, keys, priority):
    rows, alternatives = {}, {}
    for key, providers in ev.index.file_sources(ev.name, keys).items():
        chain = [p for p in providers if p['priority'] is not None]
        pg = next((p for p in chain if p['priority'] == priority), None)
        other = next((p for p in chain if p is not pg), None)
        alternatives[key] = [p for p in providers if p is not pg and p is not other]
        rows[key] = pg, other, chain[0] if chain else None
    paths = (p['path'] for pg, other, _ in rows.values() for p in (pg, other) if p)
    checksums = {}
    for path, digest, crc, error in ev.index.checksums(paths, limit=MESH_LIMIT):
        if digest is None:
            ev.issue(path, error or 'Missing indexed file', kind='read')
        checksums[path] = crc, digest
    return rows, checksums, alternatives


def _loose_matches(ev, alternatives, differences):
    """Only hash alternatives for reported paths. Keep the original decision intact."""
    wanted = {p['path']: (row, p) for row in differences for p in alternatives[row['path']]}
    for path, digest, crc, error in ev.index.checksums(wanted, limit=MESH_LIMIT):
        row, provider = wanted[path]
        if digest is None:
            ev.issue(path, error or 'Missing indexed file', kind='read', alternative=True)
        elif crc == row['expectedOriginal']:
            row['originalMatches'].append(mesh_provider(provider, crc, relation=alternative_relation(provider)))


def _crc(value):
    return type(value) is int and 0 <= value <= 0xffffffff


def _input(ev, key, source, archive_lookup, checksums):
    if source:
        crc, digest = checksums[source['path']]
        return 'loose', (crc, source['name'], digest)
    if archive_lookup is not None:
        try:
            candidate = archive_lookup(key)
            if candidate is not None:
                crc, archive = candidate
                if not _crc(crc) or not isinstance(archive, str) or not archive:
                    raise ValueError('Invalid archive lookup result')
                return 'archive', (crc, archive, None)
        except (TypeError, ValueError, OSError, LookupError) as exc:
            ev.issue(key, exc, kind='read')
    return 'unresolved', (None, None, None)


def _compare(actual, expected):
    return 'unresolved' if actual is None else 'matched' if actual == expected else 'changed'


def _manifest(ev, layer, archive_lookup, position):
    raw = ev.json(layer['path'])
    original, patched, final, origins = Counter(), Counter(), Counter(), Counter()
    differences, checks, seen, proof = [], {}, set(), sha256()
    if not isinstance(raw, dict):
        ev.issue(layer['path'], 'Expected an object of mesh checksums')
        raw = {}
    for relative, row in raw.items():
        try:
            key = _data_path(relative).casefold()
            if key in seen:
                checks.pop(key, None)
                raise ValueError('Duplicate mesh')
            seen.add(key)
            if not key.endswith('.nif') or not isinstance(row, dict):
                raise ValueError('Invalid mesh')
            before, after = row.get('crc32original'), row.get('crc32patched')
            if not _crc(before) or not _crc(after):
                raise ValueError('Invalid CRC32')
            checks[key] = before, after
        except ValueError as exc:
            ev.issue(layer['path'], f'{relative}: {exc}')
    rows, checksums, alternatives = _mesh_sources(ev, checks, layer['priority'])
    groups = defaultdict(list)
    for key, (pg, other, winner) in rows.items():
        before, after = checks[key]
        kind, (current, source, sha) = _input(ev, key, other, archive_lookup, checksums)
        output, output_sha = checksums[pg['path']] if pg else (None, None)
        old, built = _compare(current, before), _compare(output, after) if pg else 'missing'
        actual = output if pg is not None and winner is pg else current
        last = _compare(actual, after)
        origins[kind] += 1
        original[old] += 1
        patched[built] += 1
        final[last] += 1
        overridden = pg is not None and winner is not pg
        if overridden:
            final['overridden'] += 1
        for value in (key, kind, source, sha, current, output_sha, output):
            proof.update((str(value) + '\0').encode('utf-8'))
        if old != 'matched' or built != 'matched' or overridden:
            if old != 'matched':
                groups['pg_original_' + old].append(len(differences))
            if built != 'matched':
                groups['pg_patched_mismatch'].append(len(differences))
            if overridden:
                groups['pg_output_overridden'].append(len(differences))
            provider = (mesh_provider(other, current) if other else
                        mesh_provider({}, current, archive=source) if kind == 'archive' else None)
            differences.append(dict(path=key, original=old, patched=built, winner=last,
                                    origin=kind, originalSource=source, expectedOriginal=before,
                                    actualOriginal=current, expectedPatched=after, actualPatched=output,
                                    actualWinner=actual, winnerSource=winner['name'] if winner else source,
                                    inputProvider=provider, originalMatches=[],
                                    winnerProvider=mesh_provider(winner, actual) if winner else provider))
    _loose_matches(ev, alternatives, differences)
    if original['unresolved']:
        ev.issue(layer['path'], 'Original source not established for one or more meshes', kind='coverage')
    for rule, indices in groups.items():
        ev.finding(rule, layer['name'], f'{len(indices)} of {len(checks)} validated manifest paths',
                   pgManifest=position, modelIndices=indices)
    return dict(source=layer['name'], priority=layer['priority'], path=layer['path'], total=len(raw), checked=len(checks),
                original=dict(original), patched=dict(patched), winner=dict(final),
                origins=dict(origins), differences=differences, evidenceSha256=proof.hexdigest())


def parallax(ev, archive_lookup, archive_enrich=None):
    """Do not follow manifest paths. Only compare files from known sources or the archive callback."""
    issue_start, alternative_start = len(ev.issues), len(ev.alternatives)
    pg = dict(archiveLookup=archive_lookup is not None,
              matchScope='looseAndBsa' if archive_enrich is not None else 'loose',
              manifests=[_manifest(ev, p, archive_lookup, i) for i, p in enumerate(ev.files.get(PG, ()))])
    if archive_enrich is not None:
        archive_enrich(pg, ev)
    # An invalid disabled BodySlide project does not limit the mesh search.
    # Missing originals are search outcomes, not failures to read alternatives.
    pg['matchesComplete'] = (ev.projection_complete and ev.alternative_projection_complete
                             and len(ev.alternatives) == alternative_start
                             and all(i['kind'] == 'coverage' for i in ev.issues[issue_start:]))
    for manifest in pg['manifests']:
        rows = manifest['differences']
        counts = Counter()
        for row in rows:
            counts.update(sorted({item['relation'] for item in row['originalMatches']}))
        manifest['matchSummary'] = dict(paths=len(rows), withMatches=sum(bool(row['originalMatches']) for row in rows),
                                        byRelation=dict(counts))
    return pg

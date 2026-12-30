"""Connect to the Bridge physical inventory without launching a generator."""
from collections import Counter

ADVICE = {
    'generator_target_missing': 'Check the executable output assignment and restore its destination before generating.',
    'generator_target_inactive': 'Compare the assigned output target with the enabled layers of this profile.',
    'generator_empty_layer': 'Check whether a generation ended with files in another output or Overwrite.',
    'layer_fully_overridden': 'Inspect winning paths before drawing conclusions about the covered layer.',
    'plugin_unstarred_with_resources': 'Verify if the resources are designed to run without the disabled plugin.',
    'plugin_missing_active_source': 'Locate the active plugin file in enabled sources.',
    'shared_behavior_output': 'Check whether this Data behavior is intended for every profile using the installation.',
    'pandora_module_unselected': 'Compare installed modules with the selected generator inputs.',
    'pandora_framework_mismatch': 'Check active frameworks, selected modules and behavior signatures together.',
    'pandora_output_missing': 'Locate the generated output for this build. Templates alone cannot confirm a successful generation.',
    'pandora_scene_gap': 'Compare scene labels with available animation and behavior sources.',
    'bodyslide_choice_conflict': 'Compare all choices for the same normalized output with the expected project and body.',
    'generator_alternative_unreadable': 'Check the disabled or covered alternative separately if it will be used.',
    'generator_coverage': 'Inspect invalid project data and unresolved origins separately from input read failures.',
    'generator_read': 'Check Bridge generator input access, versions and projection issues before using the output.',
    'bodyslide_invalid_xml': 'Check the reported project or configuration with an XML parser.',
    'bodyslide_unconfigured': 'Check the BodySlide destination and active projects for this profile.',
    'pg_original_changed': 'Compare the current input with the saved CRC and other copies at that path. A match alone does not establish which mod was used.',
    'pg_original_unresolved': 'Check the active sources and inferred archive order. A matching alternative is a clue, not a reason to enable a mod.',
    'pg_patched_mismatch': 'Compare the patched file in its own output layer against the manifest.',
    'pg_output_overridden': 'Check whether the winning provider intentionally replaces generated output.',
}
_RISKS = {'generator_target_missing', 'generator_target_inactive', 'generator_empty_layer',
          'plugin_missing_active_source', 'pandora_framework_mismatch', 'bodyslide_invalid_xml',
          'pg_original_changed', 'pg_patched_mismatch', 'pg_output_overridden'}


def layer_versions(layer, providers):
    """MO2 package labels only. They do not establish file or API versions."""
    detail = dict(layer)
    if layer['kind'] == 'mod':
        detail['packageVersion'] = providers.get(layer['name'], {}).get('version') or None
    if layer.get('overriddenBy'):
        detail['overriddenByVersions'] = {
            name: providers.get(name, {}).get('version') or None for name in layer['overriddenBy']
        }
    return detail


def _inventory(layers, behaviors, emit):
    """Use the same physical provider chains as the generator report."""
    tools = ('nemesis', 'fnis', 'pandora', 'dyndolod', 'texgen', 'synthesis', 'bodyslide')
    candidates = {layer['name'] for layer in layers
                  if any(t in layer['name'].casefold() for t in tools)}
    overrides = Counter()
    for row in sorted(behaviors, key=lambda r: r['path']):
        winner = row['source']
        if winner not in candidates:
            for lower in row['providers'][1:]:
                if lower in candidates:
                    overrides[lower, winner] += 1
    for (source, winner), count in overrides.items():
        emit('review', 'behavior_output_shadowed', source, winner=winner, count=count)
    return sorted(candidates)


def collect(index, profile, assets, emit, providers):
    name = profile['profile']
    try:
        from mo2aibridge_research import generator_inputs
        evidence = generator_inputs.inspect(index, profile, archive_lookup=assets.archive_lookup,
                                            archive_enrich=assets.enrich)
        if evidence['schema'] != 'mo2-bridge/generators/1' or evidence['profile'] != name:
            raise ValueError('Bridge generator evidence for wrong schema or profile')
    except (ImportError, ValueError, OSError) as exc:
        emit('gap', 'generator_read', name, reason=str(exc))
        # Preserve loose-only coverage if the full generator report failed.
        rows = [dict(path=key, source=chain[0]['name'], providers=[p['name'] for p in chain])
                for key in assets.animations if key.startswith('meshes/') and '/behaviors/' in key
                and (chain := assets.files.get(key))]
        candidates = _inventory(index.layers(name), rows, emit)
        return dict(candidates=candidates, behaviorFiles=len(rows), freshness='unverified',
                    sources=dict(Counter(r['source'] for r in rows))), {}
    read_complete = evidence.get('readComplete', evidence['complete'])
    if not read_complete:
        emit('gap', 'generator_read', name, issues=evidence['issues'])
    elif not evidence['complete']:
        emit('review', 'generator_coverage', name, count=len(evidence['issues']), examples=evidence['issues'][:4])
    for row in evidence['findings']:
        detail = {k: v for k, v in row.items() if k not in ('rule', 'subject')}
        emit('risk' if row['rule'] in _RISKS else 'review', row['rule'], row['subject'], **detail)
    alternatives = evidence.get('alternativeIssues', [])
    if alternatives:
        emit('review', 'generator_alternative_unreadable', name, count=len(alternatives), examples=alternatives[:6])
    game = evidence['behaviors']['game']
    other = evidence['behaviors'].get('otherMeshes', [])
    candidates = _inventory(evidence['layers'], game + other, emit)
    counts = Counter(r['source'] for r in game)
    # Full layer and project lists stay accessible through Bridge. Keep actionable exceptions here.
    body = evidence['bodyslide']
    brief = {k: v for k, v in body.items() if k not in ('projects', 'outputs')}
    brief.update(projectCount=len(body['projects']), outputCount=len(body['outputs']))
    summary = dict(complete=evidence['complete'], readComplete=read_complete, issues=evidence['issues'],
                   schema=evidence['schema'], candidates=candidates,
                   behaviorFiles=len(game), sources=dict(counts), behaviors=evidence['behaviors'],
                   otherBehaviorFiles=len(other),
                   alternativesComplete=evidence.get('alternativesComplete'), alternativeIssues=alternatives,
                   inputDocuments=len(evidence['documents']), settings=evidence['settings'],
                   layers=[layer_versions(layer, providers) for layer in evidence['layers']],
                   pluginBindings=evidence['pluginBindings'],
                   pandora=evidence['pandora'], bodyslide=brief, pg=evidence['pg'],
                   freshness='per-manifest-only')
    return summary, body


def alternatives(index, name, findings, body):
    rows = [row for row in findings if row['rule'] in ('missing_model', 'other_model_reference',
                                                       'base_model_reference', 'missing_texture')]
    paths = sorted({p for row in rows for p in row['paths']})
    if not paths:
        return
    from mo2_readers.bridge_vfs import _data_path
    plain = []
    for path in paths:
        try:
            plain.append(_data_path(path))
        except ValueError:
            # A malformed in-file reference remains in the finding, never becomes a filesystem path.
            continue
    sources = index.file_sources(name, plain) if hasattr(index, 'file_sources') else None
    from_project = {}
    wanted = set(paths)
    for project in body.get('projects', ()):
        for path in wanted.intersection(project['outputs']):
            from_project.setdefault(path, []).append({k: project.get(k) for k in ('source', 'enabled', 'selected', 'path')})
    for row in rows:
        row['sourceLookup'] = sources is not None and all(p in sources for p in row['paths'])
        row['alternatives'] = {
            p: dict(layers=[dict(source=i['name'], enabled=i['enabled']) for i in (sources or {}).get(p, ())],
                    projects=from_project.get(p, [])) for p in row['paths']
            if (sources or {}).get(p) or from_project.get(p)}
        row['pathsWithLooseAlternative'] = sum(bool(v['layers']) for v in row['alternatives'].values())
        if row['rule'] == 'missing_texture':
            row['linkedWithLooseAlternative'] = sum(bool(row['alternatives'].get(p, {}).get('layers'))
                                                    for p in row['referencedPaths'])

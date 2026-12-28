"""Match saved generator metadata, loose behavior files and literal animation labels."""
from collections import Counter, defaultdict
import json
import re

from skyrim_autotest.bridge_vfs import _data_path
from .generator_inputs import MODULES, SCENES, _relevant

ACTORS = 'meshes/actors/character/'
ACTIVE = 'pandora_engine/activemods.json'
PREVIOUS = 'pandora_engine/previousoutput.txt'


def _codes(ev):
    if ACTIVE not in ev.files:
        return None
    path = ev.files[ACTIVE][0]['path']
    entries = ev.json(path)
    if not isinstance(entries, list):
        ev.issue(path, 'Expected an array of module states')
        return None
    selected, seen = [], set()
    for row in entries:
        if (not isinstance(row, dict) or not isinstance(row.get('code'), str) or not row['code']
                or type(row.get('active')) is not bool or row['code'].casefold() in seen):
            ev.issue(path, 'Invalid or duplicate module state')
            return None
        code = row['code'].casefold()
        seen.add(code)
        if row['active']:
            selected.append(code)
    return selected


def _previous(ev):
    if PREVIOUS not in ev.files:
        return []
    source = ev.files[PREVIOUS][0]
    lines = ev.parse(source['path'], lambda data: data.decode('utf-8-sig').splitlines())
    rows = []
    for line in lines or ():
        if not line.strip():
            continue
        # Paths can refer to an old installation. Never resolve or read them.
        parts = line.strip().replace('\\', '/').casefold().split('/')
        try:
            key = _data_path('/'.join(parts[parts.index('meshes'):]))
        except ValueError:
            ev.issue(source['path'], 'Unrecognised historical output path')
            continue
        providers = ev.files.get(key, ())
        if not _relevant(key):
            state = 'uninspected'
            ev.issue(source['path'], 'Unsupported output type: ' + key)
        elif not providers:
            state = 'missing'
        elif providers[0]['priority'] == source['priority']:
            state = 'same-layer'
        elif any(p['priority'] == source['priority'] for p in providers):
            state = 'overridden'
        else:
            state = 'other-layer'
        rows.append(dict(path=key, state=state, source=source['name'],
                         winner=providers[0]['name'] if providers else None))
    return rows


def _markers(ev):
    markers = {}
    for key in ('characters/defaultmale.hkx', 'characters female/defaultfemale.hkx'):
        providers = ev.files.get(ACTORS + key)
        if not providers:
            continue
        raw = ev.read(providers[0]['path'])
        if raw is not None:
            lower = raw.lower()
            markers[key.split('/')[-1]] = dict(source=providers[0]['name'], path=ACTORS + key,
                                               bfco=lower.count(b'bfco_'), mco=lower.count(b'mco_'))
    return markers


def _frameworks(ev, bindings, codes, markers):
    frameworks = set()
    for row in bindings:
        if not row['selected'] or row['state'] not in ('starred', 'implicit'):
            continue
        plugin = row['plugin'].casefold()
        if plugin in ('scsi-actbfco-main.esp', 'bfco.esp'):
            frameworks.add('bfco')
        if plugin in ('attack_mco.esp', 'attack - mco.esp', 'attack - mco_dxp.esp'):
            frameworks.add('mco')
    for framework in sorted(frameworks):
        opposite = 'mco' if framework == 'bfco' else 'bfco'
        for key, marker in markers.items():
            if marker[opposite] and not marker[framework]:
                ev.finding('pandora_framework_mismatch', key,
                           f"Active {framework.upper()} plugin. Literal {opposite}_ markers: {marker[opposite]}, "
                           f"{framework}_ markers: 0. Recorded selection: {codes}")
    return sorted(frameworks)


def _variants(name):
    # OStim speeds reference a shared name, while multi-actor events append an actor index.
    yield name
    base, _, actor = name.rpartition('_')
    if base and actor.isdecimal():
        yield base


def _scene(raw):
    """Keep ambiguity local. An unrelated duplicate field cannot hide a speed."""
    def relevant(pairs):
        values = {}
        for key, value in pairs:
            if key in ('speeds', 'animation') and key in values:
                raise ValueError('Duplicate OStim field: ' + key)
            values[key] = value
        return values
    return json.loads(raw, object_pairs_hook=relevant)


def _scenes(ev, game):
    scenes = [providers[0] for key, providers in ev.files.items() if key.startswith(SCENES)]
    refs = defaultdict(list)
    for source in scenes:
        obj = ev.parse(source['path'], _scene)
        if obj is None:
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get('speeds', []), list):
            ev.issue(source['path'], 'Unrecognised OStim scene')
            continue
        for pos, speed in enumerate(obj.get('speeds', [])):
            if not isinstance(speed, dict) or not isinstance(speed.get('animation'), str) or not speed['animation']:
                ev.issue(source['path'], 'Unrecognised animation reference')
                continue
            refs[speed['animation'].casefold()].append((source['path'], pos))
    labels, scanned, declared = set(), [], defaultdict(set)
    if refs:
        for item in game:
            key = item['path']
            if not key.startswith(ACTORS + 'behaviors/'):
                continue
            raw = ev.read(ev.files[key][0]['path'], limit=64 * 1024**2)
            if raw is None:
                continue
            scanned.append(key)
            for token in re.finditer(rb'[a-z0-9_-]+', raw.lower()):
                for name in _variants(token[0].decode('ascii')):
                    if name in refs:
                        labels.add(name)
        for key, providers in ev.files.items():
            if not key.startswith(MODULES) or not key.endswith('/0_master/#0106.txt'):
                continue
            text = ev.parse(providers[0]['path'], lambda data: data.decode('utf-8-sig'))
            if text is None:
                continue
            for token in re.findall(r'<hkcstring>([^<]+)</hkcstring>', text.casefold()):
                for name in _variants(token):
                    if name in refs:
                        declared[key.split('/')[2]].add(name)
    modules = {}
    for code, names in sorted(declared.items()):
        count = sum(len(refs[n]) for n in names)
        absent = sorted(names - labels)
        gap = sum(len(refs[n]) for n in absent)
        modules[code] = dict(references=count, unmatched=gap if scanned else None,
                             examples=[dict(animation=n, document=refs[n][0][0], speed=refs[n][0][1])
                                       for n in absent[:5]] if scanned else [])
        if gap and scanned and ACTIVE in ev.files:
            ev.finding('pandora_scene_gap', code,
                       f'{gap} of {count} source-linked references lack literal labels in scanned loose HKX')
    return dict(documents=len(scenes), references=sum(map(len, refs.values())), unique=len(refs),
                scanned=scanned, matched=sum(len(refs[n]) for n in labels) if scanned else None,
                modules=modules, evidence='loose-literal-labels')


def behaviors(ev, bindings):
    game, other, templates, modules = [], [], Counter(), {}
    for key, providers in ev.files.items():
        first = providers[0]
        if key.startswith(MODULES) and key.endswith('/info.ini') and len(key.split('/')) == 4:
            modules[key.split('/')[2]] = first['name']
        if not key.endswith('.hkx') or '/behaviors/' not in key:
            continue
        if key.startswith('meshes/'):
            category = game if key.startswith('meshes/actors/') else other
            category.append(dict(path=key, source=first['name'], providers=[p['name'] for p in providers]))
            if first['kind'] == 'data':
                ev.finding('shared_behavior_output', key, 'Loose game Data supplies this behavior across profiles')
        elif key.startswith(('pandora_engine/', 'nemesis_engine/')):
            templates[first['name']] += 1
    codes, previous, markers = _codes(ev), _previous(ev), _markers(ev)
    frameworks = _frameworks(ev, bindings, codes, markers)
    missing = [r for r in previous if r['state'] == 'missing']
    if missing or modules and ACTIVE not in ev.files and PREVIOUS not in ev.files:
        ev.finding('pandora_output_missing', ev.name, f'Missing recorded paths: {len(missing)}. '
                   f'Module sources: {len(modules)}. ActiveMods.json present: {ACTIVE in ev.files}. '
                   f'PreviousOutput.txt present: {PREVIOUS in ev.files}')
    unselected = sorted(modules.keys() - set(codes)) if codes is not None else None
    if unselected:
        ev.finding('pandora_module_unselected', ev.name,
                   'Available modules absent from the recorded selection: ' + ', '.join(unselected))
    return (dict(game=game, otherMeshes=other, templates=dict(templates)),
            dict(codes=codes or [], selectionKnown=codes is not None, modules=sorted(modules),
                 moduleSources=modules, markers=markers,
                 activeSource=ev.files[ACTIVE][0]['name'] if ACTIVE in ev.files else None,
                 unselected=unselected, previous=previous, frameworks=frameworks,
                 scenes=_scenes(ev, game)))

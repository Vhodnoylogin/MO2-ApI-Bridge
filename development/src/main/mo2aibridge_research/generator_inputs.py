"""Evidence for offline generator checks. No generator, profile or game is started."""
from collections import Counter, defaultdict
import configparser
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote

from mo2_readers.bridge_vfs import _part
from .profile_layers import PLUGINS, _extended, build, is_plugin
from . import saved_profiles

SCHEMA = 'mo2-bridge/generators/1'
BS = 'calientetools/bodyslide/'
PG = 'parallaxgen_diff.json'
SCENES = 'skse/plugins/ostim/scenes/'
MODULES = ('nemesis_engine/mod/', 'pandora_engine/mod/')


def _relevant(key):
    if key.endswith(('.osp', *PLUGINS)):
        return True
    if key.startswith(MODULES):
        return key.endswith(('/info.ini', '/0_master/#0106.txt'))
    if key.endswith('.hkx'):
        return any(segment in key for segment in ('/behaviors/', '/characters/', '/characters female/'))
    return (key in (PG, BS + 'buildselection.xml', BS + 'config.xml', 'pandora_engine/activemods.json',
                    'pandora_engine/previousoutput.txt', BS + 'bodyslide.exe', BS + 'bodyslidex64.exe')
            or key.startswith(SCENES) and key.endswith('.json'))


def _settings(raw, section, *, strict=True):
    cfg = configparser.ConfigParser(interpolation=None, strict=strict, delimiters=('=',))
    cfg.optionxform = str
    cfg.read_string(raw.decode('utf-8-sig'))
    if cfg.defaults():
        raise ValueError('Unexpected inherited settings')
    if not cfg.has_section(section):
        return {}
    return _unique((unquote(k, errors='strict'), saved_profiles._setting(v))
                   for k, v in cfg.items(section))


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate field')
        result[key] = value
    return result


class _Evidence:
    def __init__(self, index, record):
        self.index, self.record = index, record
        self.name = record['profile']
        coverage = index.coverage(self.name)
        self.projection_complete = coverage['complete']
        self.alternative_projection_complete = coverage['alternativesComplete']
        self.issues = [dict(issue, kind='read') for issue in coverage['issues']]
        self.alternatives = [dict(issue, kind='read') for issue in coverage['alternativeIssues']]
        self.findings, self.docs = [], {}
        self.files, self.inactive = defaultdict(list), defaultdict(list)
        self.layers, self.disabled = [], []
        self.archive_names = set()

    def finding(self, rule, subject, detail, **evidence):
        self.findings.append(dict(rule=rule, subject=subject, detail=detail, **evidence))

    def issue(self, path, reason, *, kind='invalid', alternative=False):
        issues = self.alternatives if alternative else self.issues
        issues.append(dict(path=str(path), reason=str(reason), kind=kind))

    def read(self, path, *, optional=False, limit=16 * 1024**2, alternative=False):
        path = str(path)
        doc = self.docs[path] = dict(path=path, status='unreadable')
        try:
            digest, _, raw = self.index.read_input(path, limit=limit)
        except (OSError, ValueError) as exc:
            self.issue(path, exc, kind='read', alternative=alternative)
            return None
        if raw is None:
            doc.update(status='missing')
            if not optional:
                self.issue(path, 'missing', kind='read', alternative=alternative)
        else:
            doc.update(status='present', bytes=len(raw), sha256=digest)
        return raw

    def parse(self, path, decode, *, optional=False):
        raw = self.read(path, optional=optional)
        if raw is None:
            return None
        try:
            return decode(raw)
        except (ValueError, RecursionError, configparser.Error) as exc:
            self.issue(path, exc)
            return None

    def json(self, path):
        return self.parse(path, lambda raw: json.loads(raw, object_pairs_hook=_unique))

    def collect(self):
        # A physical inventory includes disabled layers and layers that contribute
        # no winning file. Count whole layers before selecting formats to inspect.
        winners = {}
        for source in self.index.ordered_sources(self.name):
            active = source['priority'] is not None
            count, plugins = self.index.file_counts(source)
            layer = dict(source, files=count, wins=0, resources=count-plugins,
                         plugins=plugins, winningResources=0)
            (self.layers if active else self.disabled).append(layer)
            overridden = Counter()
            for identity, relative in self.index.entries(source):
                namespace, key = identity
                if namespace == 'Data' and key.endswith('.bsa') and '/' not in key:
                    self.archive_names.add(key)
                if active:
                    winner = winners.setdefault(identity, source)
                    if winner is source:
                        layer['wins'] += 1
                        layer['winningResources'] += not is_plugin(identity)
                    else:
                        overridden[winner['name']] += 1
                elif not (key.endswith('.osp') or key.startswith(BS)):
                    continue
                if namespace != 'Data' or not _relevant(key):
                    continue
                path = _extended(os.path.join(source['path'], relative.replace('/', os.sep)))
                (self.files if active else self.inactive)[key].append(dict(source, path=path))
            if not active or source['kind'] != 'mod':
                continue
            if not layer['files']:
                meta = Path(source['path']) / 'meta.ini'
                layer['metaIni'] = self.read(meta, optional=True) is not None
                if re.search(r'\boutput\b', source['name'], re.I):
                    self.finding('generator_empty_layer', source['name'],
                                 'No usable files. meta.ini present: ' + str(layer['metaIni']))
            elif not layer['wins']:
                layer['overriddenBy'] = dict(overridden)
                self.finding('layer_fully_overridden', source['name'],
                             f"{layer['files']} paths. Winners: " + ', '.join(overridden))

    def settings(self):
        if not _part(self.name) or '/' in self.name or '\\' in self.name:
            raise ValueError('Expected a single local profile name')
        folder = Path(self.index.saved['paths']['profiles']) / self.name
        if folder / 'modlist.txt' != Path(self.record['documents']['modlist.txt']['path']):
            raise ValueError('Order document outside the saved profile')
        settings = folder / 'settings.ini'
        overrides = self.parse(settings, lambda data: _settings(data, 'custom_overwrites'), optional=True)
        mods = {p['name'].casefold(): p for p in self.layers + self.disabled if p['kind'] == 'mod'}
        targets = []
        for tool, target in (overrides or {}).items():
            layer = mods.get(target.casefold())
            if not _part(target) or '/' in target or '\\' in target:
                status = 'unknown'
                self.issue(settings, 'Invalid output name: ' + tool)
            elif layer:
                status = {True: 'active', False: 'disabled', None: 'unlisted'}[layer['enabled']]
            elif any(i['reason'] == 'redirected' and i.get('mod', '').casefold() == target.casefold()
                     for i in self.alternatives):
                # A disabled mod root can itself be a skipped junction.
                status = 'disabled'
            else:
                status = 'missing' if target and self.projection_complete else 'unknown'
            targets.append(dict(tool=tool, target=target, status=status))
            if status != 'active':
                rule = 'generator_target_missing' if status == 'missing' else 'generator_target_inactive'
                self.finding(rule, tool, f'{target} ({status})')
        ini = Path(self.index.saved['paths']['instance']) / 'ModOrganizer.ini'

        def programs(raw):
            if sha256(raw).hexdigest() != self.index.saved['iniSha256']:
                raise ValueError('Instance settings changed')
            executables = _settings(raw, 'customExecutables', strict=False)
            return [v for k, v in executables.items()
                    if k.endswith('\\title') and ('bodyslide' in v.casefold()
                    or 'bodyslide' in Path(executables.get(k[:-5] + 'binary', '')).name.casefold())]

        executables = self.parse(ini, programs)
        status = 'present' if overrides is not None else self.docs[str(settings)]['status']
        if overrides is None and status == 'present':
            status = 'invalid'
        return dict(status=status, path=str(settings), targets=targets, bodySlidePrograms=executables)

    def bindings(self):
        saved = {r['plugin'].casefold(): r for r in self.record['plugins']}
        sources = {(p['kind'], p['name']): p for p in self.layers + self.disabled}
        bindings = []
        physical = set()
        for entry in self.index.plugin_sources(self.name):
            key = entry['plugin'].casefold()
            physical.add(key)
            info = saved.get(key, {})
            state = info.get('state', 'unknown')
            winner = self.files[key][0] if key in self.files else None
            selected = winner is not None and winner['priority'] == entry['priority']
            layer = sources[entry['kind'], entry['name']]
            binding = dict(plugin=entry['plugin'], source=entry['name'], kind=entry['kind'],
                           enabled=entry['enabled'], state=state, priority=entry['priority'],
                           winner=winner['name'] if winner else None, path=entry['path'], selected=selected,
                           resources=layer['resources'], winningResources=layer['winningResources'])
            bindings.append(binding)
            if selected and state == 'unstarred' and layer['winningResources']:
                self.finding('plugin_unstarred_with_resources', entry['plugin'],
                             f"{entry['name']} has {layer['winningResources']} winning resource paths")
        for key, row in saved.items():
            if key not in physical:
                bindings.append(dict(plugin=row['plugin'], source=None, kind=None, enabled=None, state=row['state'],
                                     priority=None, winner=None, path=None, selected=False,
                                     resources=None, winningResources=None))
            if key not in self.files and row['state'] in ('starred', 'implicit'):
                self.finding('plugin_missing_active_source', row['plugin'], 'No active loose provider')
        return bindings


def report(saved, name):
    """Read one profile without an external BSA reader and pin all physical inputs."""
    index = build(saved)
    result = inspect(index, name)
    index.recheck()
    return dict(result, source='physical', archiveMembers='not-inspected')


def inspect(index, profile, *, archive_lookup=None, archive_enrich=None):
    """Inspect saved inputs and physical winners. Call index.recheck() before reporting."""
    from .generator_builds import bodyslide, parallax
    from .generator_behaviors import behaviors

    if index.view != 'physical':
        raise ValueError('Generator evidence requires a physical index')
    name = profile if isinstance(profile, str) else profile['profile']
    record = next((r for r in index.saved['profiles'] if r['profile'] == name), None)
    if record is None or not isinstance(profile, str) and record != profile:
        raise ValueError('Expected the indexed saved profile')
    evidence = _Evidence(index, record)
    evidence.collect()
    settings = evidence.settings()
    bindings = evidence.bindings()
    game, pandora = behaviors(evidence, bindings)
    body = bodyslide(evidence, settings)
    pg = parallax(evidence, archive_lookup, archive_enrich)
    issues = evidence.issues
    read_complete = evidence.projection_complete and not any(issue['kind'] == 'read' for issue in issues)
    return dict(schema=SCHEMA, profile=name, atomic=False, complete=read_complete and not issues,
                readComplete=read_complete, issues=issues, documents=list(evidence.docs.values()),
                alternativeIssues=evidence.alternatives, alternativesComplete=not evidence.alternatives,
                settings=settings, layers=evidence.layers, inactiveLayers=evidence.disabled,
                pluginBindings=bindings, behaviors=game, pandora=pandora, bodyslide=body, pg=pg,
                findings=evidence.findings)

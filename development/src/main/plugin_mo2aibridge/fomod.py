"""Declarative FOMOD inspection and conservative selection planning, without installation."""
from bisect import bisect_left
from contextlib import contextmanager
import os
from functools import partialmethod
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

from .archives import (CONFIG_LIMIT, archive_member, checked_archive, file_sha256, is_config,
                       selection_mappings)
from .base import parameters, safe, setting_bool, valid_component
from .plugingraph import plugin_activation
from .vfsverify import file_stamp


_SECTIONS = {'moduleName', 'moduleImage', 'moduleDependencies', 'requiredInstallFiles',
             'installSteps', 'conditionalFileInstalls'}


def parse(xml):
    if len(xml) > CONFIG_LIMIT:
        raise ValueError('ModuleConfig exceeds 2 MB')
    try:
        text = xml.decode('utf-16' if xml.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
        if '<!DOCTYPE' in text.upper() or '\0' in text:
            raise ValueError('Unsupported XML')
        root = ET.fromstring(text)
    except (ET.ParseError, UnicodeError) as exc:
        raise ValueError('Invalid ModuleConfig') from exc
    if root.tag != 'config':
        raise ValueError('Expected config')
    todo = [(root, 0)]
    while todo:
        node, depth = todo.pop()
        if depth > 48:
            raise ValueError('XML nesting limit')
        todo.extend((child, depth + 1) for child in node)
    return root


def condition(node, states, flags, depth=0):
    if node is None:
        return True
    if depth > 40:
        raise ValueError('Dependency nesting limit')
    if node.tag == 'fileDependency':
        key = node.get('file', '').replace('\\', '/').casefold()
        if states.get(key) is not None and node.get('state') in ('Active', 'Inactive', 'Missing'):
            return states[key] == node.get('state')
    elif node.tag == 'flagDependency':
        if node.get('flag') in flags and node.get('value') is not None:
            return flags[node.get('flag')] == node.get('value')
    elif node.tag in ('dependencies', 'moduleDependencies', 'visible'):
        op = node.get('operator', 'And')
        if len(node) and op in ('And', 'Or'):
            values = [condition(child, states, flags, depth + 1) for child in node]
            decisive = op == 'Or'
            if decisive in values:
                return decisive
            if None not in values:
                return not decisive
    return None


def option_type(plugin, states, flags):
    fixed = plugin.find('typeDescriptor/type')
    if fixed is not None:
        return fixed.get('name')
    dynamic = plugin.find('typeDescriptor/dependencyType')
    if dynamic is None:
        return None
    for pattern in dynamic.findall('patterns/pattern'):
        dependencies = pattern.find('dependencies')
        if dependencies is None:
            return None
        applies = condition(dependencies, states, flags)
        if applies is None:
            return None
        if applies:
            value = pattern.find('type')
            return value.get('name') if value is not None else None
    default = dynamic.find('defaultType')
    return default.get('name') if default is not None else None


def rules(node):
    return ET.tostring(node, encoding='unicode') if node is not None else None


def choices(root, states, selected, *, describe=True):
    flags, groups, problems, files = {}, [], [], []
    # A legacy top-level optionalFileGroups or a second file list would otherwise
    # be silently omitted and the remaining subset could look like a valid plan.
    seen, unsupported = set(), []
    for node in root:
        if node.tag not in _SECTIONS or node.tag in seen:
            unsupported.append(node.tag)
            problems.append('unsupported-or-duplicate-section:' + node.tag)
        seen.add(node.tag)
    module = condition(root.find('moduleDependencies'), states, flags)
    if module is not True:
        problems.append('module-dependencies')
    required = root.find('requiredInstallFiles')
    if required is not None:
        files.extend(required)
    remaining = set(selected)
    if root.find('installSteps') is not None and len(root.findall('installSteps/installStep')) > 1:
        if root.find('installSteps').get('order') != 'Explicit':
            problems.append('step-order-not-explicit')
    for si, step in enumerate(root.findall('installSteps/installStep')):
        visible = condition(step.find('visible'), states, flags)
        if visible is None:
            problems.append(f'unknown-visibility:{si}')
        for gi, group in enumerate(step.findall('optionalFileGroups/group')):
            options, count = [], 0
            plugins = group.findall('plugins/plugin')
            for pi, plugin in enumerate(plugins):
                key = f'{si}.{gi}.{pi}'
                kind = option_type(plugin, states, flags)
                chosen = key in selected
                remaining.discard(key)
                count += chosen
                if describe:
                    options.append(dict(id=key, name=plugin.get('name'), type=kind, selected=chosen,
                                        description=plugin.findtext('description'),
                                        typeRules=rules(plugin.find('typeDescriptor')),
                                        flags=rules(plugin.find('conditionFlags')),
                                        files=rules(plugin.find('files'))))
                if visible is not True:
                    if chosen:
                        problems.append('hidden-or-unknown:' + key)
                    continue
                if kind not in ('Required', 'Optional', 'Recommended', 'CouldBeUsable', 'NotUsable'):
                    problems.append('unknown-type:' + key)
                if (kind == 'Required' and not chosen) or (kind == 'NotUsable' and chosen):
                    problems.append('invalid-choice:' + key)
                if chosen:
                    for flag in plugin.findall('conditionFlags/flag'):
                        name, value = flag.get('name'), flag.text or ''
                        if not name or flags.get(name, value) != value:
                            problems.append('ambiguous-flag:' + key)
                        flags[name] = value
                for entry in plugin.findall('files/*'):
                    always = entry.get('alwaysInstall', 'false').lower()
                    usable = entry.get('installIfUsable', 'false').lower()
                    if any(v not in ('true', '1', 'false', '0') for v in (always, usable)):
                        problems.append('unknown-install-flag:' + key)
                    elif chosen or always in ('true', '1') or (usable in ('true', '1') and kind != 'NotUsable'):
                        files.append(entry)
            mode = group.get('type')
            valid = {'SelectAny': True, 'SelectAll': count == len(plugins),
                     'SelectAtMostOne': count <= 1, 'SelectExactlyOne': count == 1,
                     'SelectAtLeastOne': count >= 1}.get(mode, False)
            if visible and not valid:
                problems.append(f'group:{si}.{gi}')
            if describe:
                groups.append(dict(id=f'{si}.{gi}', step=step.get('name'), visible=visible,
                                   visibility=rules(step.find('visible')), group=group.get('name'),
                                   mode=mode, selectionCount=count, countValid=valid if visible else None,
                                   options=options))
    for pattern in root.findall('conditionalFileInstalls/patterns/pattern'):
        dependencies = pattern.find('dependencies')
        applies = condition(dependencies, states, flags) if dependencies is not None else None
        if applies is None:
            problems.append('unknown-conditional-files')
        elif applies:
            files.extend(pattern.findall('files/*'))
    if remaining:
        problems.append('unknown-option')
    if not describe:
        return {}, files, problems
    return dict(name=root.findtext('moduleName'), moduleSatisfied=module, unsupportedSections=unsupported,
                prerequisites=rules(root.find('moduleDependencies')), groups=groups,
                required=rules(required), conditional=rules(root.find('conditionalFileInstalls'))), files, problems


def _folder_files(members, ordered, key):
    # Use the slash as part of the prefix so "Core" never includes "Core VR".
    prefix = key + '/'
    depth = prefix.count('/')
    if ordered is None:
        keys = (name for name in members if name.startswith(prefix))
    else:
        first = bisect_left(ordered, prefix)
        # The next code point after '/' bounds the entire prefix, including Unicode names.
        stop = bisect_left(ordered, key + chr(ord('/') + 1), first)
        keys = ordered[first:stop]
    return [(members[k], members[k].split('/', depth)[-1]) for k in keys]


def mappings(entries, members, prefix):
    winners, ties = {}, set()
    folders = sum(node.tag == 'folder' for node in entries)
    if folders * len(members) > 5_000_000:
        raise ValueError('Folder expansion limit')
    if len(entries) > 5000:
        raise ValueError('Too many file rules')
    ordered = sorted(members) if folders > 1 else None
    expanded = 0
    for node in entries:
        if node.tag not in ('file', 'folder'):
            raise ValueError('Unknown file rule')
        source = archive_member(node.get('source', '').rstrip('/\\'))
        dest = node.get('destination', source).replace('\\', '/')
        if dest.startswith('/'):
            raise ValueError('Absolute destination')
        if node.tag == 'file' and dest.endswith('/'):
            raise ValueError('Ambiguous file destination')
        dest = dest.rstrip('/')
        priority = int(node.get('priority', '0'))
        key = (prefix + source).lower()
        if node.tag == 'folder':
            found = _folder_files(members, ordered, key)
        else:
            found = [(members[key], '')] if key in members else []
            if not dest:
                dest = source.split('/')[-1]
        if not found:
            raise ValueError('Missing source: ' + source)
        expanded += len(found)
        if expanded > 50000:
            raise ValueError('Selection too large')
        for path, suffix in found:
            target = archive_member('/'.join(filter(None, (dest, suffix))))
            lower = target.casefold()
            old = winners.get(lower)
            if old is None or priority > old[0]:
                winners[lower] = (priority, path, target)
                ties.discard(lower)
            elif priority == old[0] and old[1] != path:
                ties.add(lower)
    if ties:
        raise ValueError('Ambiguous destination: ' + min(ties))
    return selection_mappings([dict(source=src, destination=dest)
                               for _, src, dest in sorted(winners.values())])


def references(root):
    return {node.get('file'): node.get('file').replace('\\', '/').casefold()
            for node in root.iter('fileDependency') if node.get('file')}


def observed_plugins(organizer, wanted):
    """Use MO2's Fomod Installer policy for unlisted, top-level plugin names."""
    if not wanted:
        return {}
    plugins = organizer.pluginList()
    states = {}
    for name in plugins.pluginNames():
        key = name.casefold()
        if key in wanted:
            active = safe(lambda: plugin_activation(plugins, name)) if key not in states else None
            states[key] = None if active is None else 'Active' if active else 'Inactive'
    # STATE_MISSING may mean Inactive to the native installer if it scans
    # disabled mods. Never guess the setting or walk mod folders on the UI thread.
    installer = 'Fomod Installer'
    if (len(states) < len(wanted) and safe(lambda: organizer.isPluginEnabled(installer)) is True
            and setting_bool(safe(lambda: organizer.pluginSetting(installer, 'see_disabled_mods'))) is False):
        import mobase
        for key, name in wanted.items():
            if (key in states or not key.endswith(('.esp', '.esm', '.esl'))
                    or not valid_component(name) or not name[:-4].strip()):
                continue
            state = safe(lambda: plugins.state(name))
            if type(state) is not bool and state == mobase.PluginState.MISSING:
                states[key] = 'Missing'
    return states


class Fomod:
    def __init__(self, ctx, archives):
        self.ctx, self.archives = ctx, archives
        self._catalog = None

    def _configs(self, archive, paths):
        if not paths:
            return []
        tmp = self.archives.extract_members(archive, paths)
        try:
            configs = []
            for path in paths:
                with (Path(tmp) / archive_member(path)).open('rb') as stream:
                    root = parse(stream.read(CONFIG_LIMIT + 1))
                configs.append((path, root, references(root)))
            return configs
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @contextmanager
    def _archive(self, body, *, discover=False):
        """Keep the digest and native state checks around the entire decision."""
        archive, digest = checked_archive(body, discover=discover)
        # Share only the last single-config archive's static data, never an
        # observation or decision. One immutable reference per request also
        # keeps concurrent reviews of different archives independent.
        stamp = file_stamp(os.stat(archive))
        key = archive, digest, stamp
        catalog = self._catalog
        if catalog is None or catalog[0] != key:
            members = self.archives.members(archive)
            paths = sorted(path for path in members.values() if is_config(path))
            if len(paths) > 8 or len(members) > 50000:
                raise ValueError('Archive inventory limit')
            if not discover and len(paths) != 1:
                raise ValueError('Selection requires exactly one FOMOD')
            catalog = key, members, self._configs(archive, paths)
        _, members, configs = catalog
        wanted = {key: name for _, _, refs in configs for name, key in refs.items()}

        def sample():
            return self.ctx.read_boundary(body), observed_plugins(self.ctx.o, wanted)

        before, states = self.ctx.run_main(sample)
        result = dict(archive=archive, archiveSha256=digest, profile=before[0])
        yield result, members, configs, states
        if file_sha256(archive) != digest or file_stamp(os.stat(archive)) != stamp:
            raise ValueError('Archive changed')
        if (before, states) != self.ctx.run_main(sample):
            raise ValueError('Profile, plugin or Bridge state changed')
        if len(configs) == 1:
            self._catalog = catalog

    def options(self, query):
        with self._archive(parameters(query), discover=True) as (result, members, configs, states):
            result['configs'] = []
            for path, root, refs in configs:
                info, _, _ = choices(root, states, set())
                observed = {name: states.get(key) for name, key in refs.items()}
                result['configs'].append(dict(info, path=path, observedPlugins=observed))
            if not configs:
                result['members'] = sorted(members.values())
            return result

    def _selection(self, body, *, expand):
        # Reuse only the option IDs and config identity. Client-supplied findings
        # cannot authorize a plan for another archive, profile or plugin state.
        prior = body.get('selection') if expand and 'options' not in body else None
        selected = prior.get('options') if isinstance(prior, dict) else body.get('options')
        if (not isinstance(selected, list) or any(not isinstance(k, str) for k in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError('Expected unique option IDs')
        with self._archive(body) as (result, members, configs, states):
            path, root, refs = configs[0]
            if prior is not None and (prior.get('config') != path or
                                      body.get('profile', result['profile']) != result['profile']):
                raise ValueError('FOMOD config or profile changed')
            info, entries, problems = choices(root, states, set(selected), describe=not expand)
            result.update(observedPlugins={name: states.get(key) for name, key in refs.items()},
                          problems=problems, selection=dict(options=selected, config=path))
            if not expand:
                return dict(result, valid=not problems, config=info)
            files = []
            if not problems:
                try:
                    files = mappings(entries, members, path[:-len('fomod/moduleconfig.xml')])
                except ValueError as exc:
                    problems.append(str(exc))
            return dict(result, files=files, resolved=not problems)

    validate = partialmethod(_selection, expand=False)
    plan = partialmethod(_selection, expand=True)

"""Plugin identities and dependency edges shared by reads, previews and guarded writes."""
from collections import defaultdict
from graphlib import TopologicalSorter

from .base import safe


def plugin_activation(plugins, name, flags=None):
    if flags is None:
        import mobase
        flags = mobase.PluginState
    state = plugins.state(name)
    return None if state == flags.MISSING else bool(state & flags.ACTIVE)


def new_master_conflicts(names, active_before, active_after, masters):
    """Find the observed required-master edges broken by the projected change."""
    conflicts = []
    for dependent, required in masters.items():
        if dependent not in active_after:
            continue
        for master in required:
            key = master.casefold()
            if key not in active_after and (dependent not in active_before or key in active_before):
                conflicts.append({'plugin': names[dependent], 'master': names.get(key, master),
                                  'reason': 'inactiveMaster' if key in names else 'missingMaster'})
    return conflicts


def _activation_sample(plugins, entries, observed):
    return {key: observed[name] if name in observed else safe(lambda: plugin_activation(plugins, name))
            for key, name in entries}


def plugin_names(visible):
    names = {name.casefold(): name for name in visible}
    return names if len(names) == len(visible) else None


def plugin_activation_snapshot(plugins, known, observed):
    """Read an unambiguous activation sample, reusing already sampled rows."""
    names = plugin_names(known)
    if names is None:
        return None
    states = _activation_sample(plugins, names.items(), observed)
    return None if None in states.values() else (names, states)


def plugin_masters(plugins, names, candidates):
    masters = {}
    for key in sorted(candidates):
        required = safe(lambda: list(plugins.masters(names[key])))
        if required is None or any(not isinstance(name, str) or not name for name in required):
            return None
        unique = {name.casefold(): name for name in required}
        masters[key] = [unique[master] for master in sorted(unique)]
    return masters


def projected_active(active, wanted):
    result = active.copy()
    for name, enabled in wanted.items():
        (result.add if enabled else result.discard)(name.casefold())
    return result


def sampled_active(plugins, names, observed):
    """Return a complete active set when possible, and keep confirmed observations."""
    if safe(lambda: set(plugins.pluginNames())) != set(names.values()):
        return None, observed
    states = _activation_sample(plugins, ((n, n) for n in names.values()), observed)
    active = None if None in states.values() else {key for key, name in names.items() if states[name]}
    return active, states


def native_peer_changes(initial, observed, targets):
    """Report observed collateral changes even if another row could not be read."""
    return {name: {'before': not state, 'after': state}
            for name, state in sorted(observed.items())
            if name not in targets and state is not None and state != (name.casefold() in initial)}


def reverse_conflicts(names, masters, restore, *views):
    return any(new_master_conflicts(names, active, projected_active(active, restore), masters)
               for active in views)


def dependent_index(masters, memory_active=None, disk_active=()):
    """Index reverse edges. For cascades include only links satisfied in one whole view."""
    dependents = defaultdict(list)
    for dependent, required in masters.items():
        for name in required:
            master = name.casefold()
            if (memory_active is None or (dependent in memory_active and master in memory_active)
                    or (dependent in disk_active and master in disk_active)):
                dependents[master].append(dependent)
    return dependents


def cascade_dependents(disabled, dependents):
    closure = set(disabled)
    queue = list(closure)
    while queue:
        for dependent in dependents.get(queue.pop(), ()):
            if dependent not in closure:
                closure.add(dependent)
                queue.append(dependent)
    return closure


def plugin_changes(wanted, before):
    return [{'plugin': name, 'from': before[name], 'to': active}
            for name, active in wanted.items() if name in before and before[name] != active]


def cascade_native_order(changes, masters):
    """Disable dependents first and enable masters first, rejecting cycles."""
    by_name = {entry['plugin'].casefold(): entry for entry in changes}
    predecessors = {key: set() for key in sorted(by_name)}
    for dependent, entry in by_name.items():
        for name in masters.get(dependent, ()):
            master = name.casefold()
            if master in by_name and by_name[master]['to'] == entry['to']:
                first, second = (master, dependent) if entry['to'] else (dependent, master)
                predecessors[second].add(first)
    ordered = TopologicalSorter({key: sorted(value) for key, value in predecessors.items()})
    return [by_name[key] for key in ordered.static_order()]


def master_links(rows, *, active_only=False):
    for row in rows.values():
        if active_only and not row['active']:
            continue
        for name in row['masters']:
            yield row, name, rows.get(name.casefold())


def master_issues(rows):
    for row, name, parent in master_links(rows, active_only=True):
        reason = ('missingMaster' if not parent else
                  'inactiveMaster' if not parent['active'] else
                  'lateMaster' if parent['loadOrder'] > row['loadOrder'] >= 0 else None)
        if reason:
            yield dict(type=reason, plugin=row['plugin'], master=name, mod=row['origin'])

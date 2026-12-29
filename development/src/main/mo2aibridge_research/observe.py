"""Read the current profile only. Never launch, select, refresh or write via Bridge."""
from pathlib import Path
import time
from urllib.parse import urlencode

from mo2_readers import bridge_vfs

from .saved_profiles import SCHEMA


def _selection(paths, pins):
    if paths is None and pins is None:
        return []
    if paths is not None and pins is not None:
        raise ValueError('Select paths or pins, not both')
    rows = paths if pins is None else pins
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected a non-empty JSON array')
    if pins is not None:
        rows = [bridge_vfs.normalize_entries([entry])[0] for entry in rows]
        if len({row['path'].casefold() for row in rows}) != len(rows):
            raise ValueError('Duplicate VFS pin')
        return rows
    distinct = {}
    for value in rows:
        path = bridge_vfs._data_path(value)
        distinct.setdefault(path.casefold(), path)
    return list(distinct.values())


def _compare(record, snapshot):
    # Compare only interpreted states. The original rows and snapshot remain available.
    mods = {r['name']: r['marker'] == '+' for r in record['documents']['modlist.txt']['rows']
            if r.get('marker') in ('+', '-') and not r['name'].casefold().endswith('_separator')}
    plugins = {r['plugin']: r['state'] in ('starred', 'implicit')
               for r in record['plugins'] if r['state'] != 'unknown'}
    differences = {}
    for key, entries in [('mod', mods), ('plugin', plugins)]:
        actual = {row[key].casefold(): row['active'] for row in snapshot[key + 's']}
        differences[key + 's'] = [
            {key: name, 'saved': value, 'observed': actual.get(name.casefold())}
            for name, value in entries.items() if actual.get(name.casefold()) != value]
    return differences


def sample_using(saved, profile, request, *, port=None, token=None, paths=None, pins=None):
    """Observe through the read channel supplied by the Bridge worker."""
    if not isinstance(saved, dict) or saved.get('schema') != SCHEMA or saved.get('source') != 'saved':
        raise ValueError('Expected a Bridge saved export')
    matches = [p for p in saved['profiles'] if p['profile'] == profile]
    if len(matches) != 1:
        raise ValueError('Expected one matching saved profile')
    rows = _selection(paths, pins)
    deadline = time.monotonic() + 60

    def read(route, body=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Observation deadline exceeded')
        return request(port, route, body, token=token, timeout=remaining)

    def profile_events(events):
        # Transfer heartbeats and download transitions do not invalidate the VFS.
        state = dict(events)
        state.pop('downloadActivity', None)
        if 'profileCursor' in state:
            state['cursor'] = state['profileCursor']
        return state

    session = read('session')
    start = read('events')
    ping = read('ping')
    roots = saved['paths']
    game = {'Skyrim Special Edition': 'SkyrimSE', 'Skyrim VR': 'SkyrimVR'}.get(saved['game'])
    if (ping.get('ok') is not True or ping.get('busyKnown') is not True or ping['busy'] is not None
            or (game and game != ping['game'])
            or ping['profile'] != profile or Path(session['profilesPath']) != Path(roots['profiles'])
            or Path(ping['modsPath']) != Path(roots['mods']) or Path(ping['overwrite']) != Path(roots['overwrite'])
            or start['serverBootId'] != session['serverBootId'] or start['mutation']['active'] is not False):
        raise ValueError('Expected the same idle instance and active profile')
    context = dict(session, profile=profile)
    target = dict(expectedServerBootId=session['serverBootId'], expectedInstance=session['instanceId'],
                  expectedProfile=profile)
    snapshot_route = 'snapshot?' + urlencode(target)
    snapshot = read(snapshot_route)
    if snapshot['profile'] != profile or snapshot['instanceId'] != session['instanceId']:
        raise ValueError('Unexpected snapshot identity')
    caps = session['capabilities']
    limit = bridge_vfs.require_capability(caps) if rows else 0
    size = min(32, limit)
    offset, files, proofs, identity = 0, [], [], None
    complete = matches[0]['complete']
    while offset < len(rows):
        batch = rows[offset:offset + size]
        started = time.monotonic()
        if pins is not None:
            proof = bridge_vfs.verify(context=context, profile_dir=str(Path(roots['profiles']) / profile),
                                      entries=batch, capabilities=caps, request=request, port=port,
                                      token=token, deadline=deadline)
            first = proof.get('observation') or proof['byteLimitedObservation']
            current = first['snapshot']['observations']['before']
            if identity is not None and identity != current:
                raise ValueError('VFS observation changed between batches')
            identity = current
            proofs.append(proof)
        else:
            reply = read('vfs/lookup', dict(target, paths=batch))
            if (reply['profile'] != profile or reply['count'] != len(batch)
                    or [row['path'] for row in reply['files']] != batch
                    or reply.get('mappingRechecked') is not False):
                raise ValueError('Unexpected VFS observation')
            complete = complete and reply.get('complete') is True
            files.extend(reply['files'])
        offset += len(batch)
        elapsed = time.monotonic() - started
        if elapsed > 0.15:
            size = max(1, size // 2)
        elif elapsed < 0.05:
            size = min(limit, size * 2)
    if snapshot != read(snapshot_route) or profile_events(start) != profile_events(read('events')):
        raise ValueError('Snapshot, event cursor, boot or mutation changed. Discard the observation.')
    if time.monotonic() > deadline:
        raise TimeoutError('Observation deadline exceeded')
    return dict(schema='mo2-bridge/observed/1', source='observed', atomic=False, events=start,
                snapshot=snapshot, activationDifferences=_compare(matches[0], snapshot),
                files=files, verification=proofs, complete=complete)

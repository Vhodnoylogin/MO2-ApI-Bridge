"""Read the current profile only. Never launch, select, refresh or write via Bridge."""
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode

from skyrim_autotest import bridge_vfs

from saved_profiles import SCHEMA


def _request(port, route, body=None, *, token, timeout):
    # Direct loopback only: no proxy, redirects, retries or accidental full-token sessions.
    connection = HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        data = json.dumps(body).encode() if body is not None else None
        connection.request('POST' if data else 'GET', '/' + route, data,
                           {'X-Token': token, 'Content-Type': 'application/json'})
        reply = connection.getresponse()
        if reply.status != 200 or reply.getheader('X-Bridge-Access') != 'research':
            raise ValueError(f'Research access required or request failed (HTTP {reply.status})')
        value = json.load(reply)
        if not isinstance(value, dict):
            raise ValueError('Expected a Bridge object')
        return value
    finally:
        connection.close()


def _selection(args):
    if not (args.pins or args.paths):
        return []
    rows = json.loads((args.pins or args.paths).read_bytes())
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected a non-empty JSON array')
    if args.pins:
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


def observe(args):
    saved = json.loads(args.saved.read_bytes())
    if not isinstance(saved, dict) or saved.get('schema') != SCHEMA or saved.get('source') != 'saved':
        raise ValueError('Expected a Bridge saved export')
    matches = [p for p in saved['profiles'] if p['profile'] == args.profile]
    if len(matches) != 1 or not 1 <= args.port <= 65535:
        raise ValueError('Expected one saved profile and a valid port')
    rows = _selection(args)
    token = args.token_file.read_text(encoding='ascii').strip()
    if not re.fullmatch('research-[0-9a-f]{32}', token):
        raise ValueError('Research access requires a separate research token')
    deadline = time.monotonic() + 60

    def read(route, body=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Observation deadline exceeded')
        return _request(args.port, route, body, token=token, timeout=remaining)

    session = read('session')
    start = read('events')
    ping = read('ping')
    roots = saved['paths']
    game = {'Skyrim Special Edition': 'SkyrimSE', 'Skyrim VR': 'SkyrimVR'}.get(saved['game'])
    if (ping.get('ok') is not True or ping.get('busyKnown') is not True or ping['busy'] is not None
            or (game and game != ping['game'])
            or ping['profile'] != args.profile or Path(session['profilesPath']) != Path(roots['profiles'])
            or Path(ping['modsPath']) != Path(roots['mods']) or Path(ping['overwrite']) != Path(roots['overwrite'])
            or start['serverBootId'] != session['serverBootId'] or start['mutation']['active'] is not False):
        raise ValueError('Expected the same idle instance and active profile')
    context = dict(session, profile=args.profile)
    target = dict(expectedServerBootId=session['serverBootId'], expectedInstance=session['instanceId'],
                  expectedProfile=args.profile)
    snapshot_route = 'snapshot?' + urlencode(target)
    snapshot = read(snapshot_route)
    if snapshot['profile'] != args.profile or snapshot['instanceId'] != session['instanceId']:
        raise ValueError('Unexpected snapshot identity')
    caps = session['capabilities']
    limit = bridge_vfs.require_capability(caps)
    size = min(32, limit)
    offset, files, proofs, identity = 0, [], [], None
    complete = matches[0]['complete']
    while offset < len(rows):
        batch = rows[offset:offset + size]
        started = time.monotonic()
        if args.pins:
            proof = bridge_vfs.verify(context=context, profile_dir=str(Path(roots['profiles']) / args.profile),
                                      entries=batch, capabilities=caps, request=_request, port=args.port,
                                      token=token, deadline=deadline)
            first = proof.get('observation') or proof['byteLimitedObservation']
            current = first['snapshot']['observations']['before']
            if identity is not None and identity != current:
                raise ValueError('VFS observation changed between batches')
            identity = current
            proofs.append(proof)
        else:
            reply = read('vfs/lookup', dict(target, paths=batch))
            if (reply['profile'] != args.profile or reply['count'] != len(batch)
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
    if snapshot != read(snapshot_route) or start != read('events'):
        raise ValueError('Snapshot, event cursor, boot or mutation changed. Discard the observation.')
    if time.monotonic() > deadline:
        raise TimeoutError('Observation deadline exceeded')
    return dict(schema='mo2-bridge/observed/1', source='observed', atomic=False, events=start,
                snapshot=snapshot, activationDifferences=_compare(matches[0], snapshot),
                files=files, verification=proofs, complete=complete)

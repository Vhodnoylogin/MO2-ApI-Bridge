"""Compare an isolated profile's projected loose files with a running Bridge.

Reads a research token only. No launch, mutation, export, report or temporary files.
Optional existing full Data CSVs make the path comparison bidirectional.
"""
import argparse
from collections import Counter
import csv
import hashlib
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import sys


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


def sample_http(saved, profile, port, token_file, *, paths=None, pins=None):
    """Test-only loopback transport, restricted to the read credential."""
    from mo2aibridge_research.observe import sample_using
    token = token_file.read_text(encoding='ascii').strip()
    if not re.fullmatch('research-[0-9a-f]{32}', token):
        raise ValueError('Research access requires a separate research token')
    if not 1 <= port <= 65535:
        raise ValueError('Expected a valid port')
    return sample_using(saved, profile, _request, port=port, token=token, paths=paths, pins=pins)


def inventory(path, expected):
    """Check each exported path and origin chain, including unexpected paths."""
    seen = set()
    extra = wrong = 0
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.DictReader(stream, delimiter=';')
        if rows.fieldnames != ['rel', 'winner', 'archive', 'providers']:
            raise ValueError('Expected a complete /vfsexport CSV')
        for row in rows:
            if None in row or None in row.values() or not row['rel']:
                raise ValueError('Malformed inventory row')
            key = row['rel'].replace('\\', '/').casefold()
            if key in seen:
                raise ValueError('Duplicate exported path: ' + row['rel'])
            seen.add(key)
            if key not in expected:
                extra += 1
            else:
                origins = expected[key]['expectedOrigins']
                if row['winner'] != origins[0] or row['providers'] != '|'.join(origins) or row['archive']:
                    wrong += 1
    return dict(extra=extra, missing=len(expected.keys() - seen), changed=wrong)


def pin_batches(projected, limit):
    """Hash each selected winner independently, bounding the work per observation."""
    pins = []
    size = 0
    for target in projected:
        source = target['providers'][0]
        if source['size'] > limit:
            continue
        if pins and (len(pins) >= 2048 or size + source['size'] > 128 * 1024**2):
            yield pins
            pins, size = [], 0
        with open(source['path'], 'rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        pins.append(dict(path=target['path'], real=source['path'], sha256=digest))
        size += source['size']
    if pins:
        yield pins


def compare(args):
    from mo2aibridge_research import profile_layers, saved_profiles
    from skyrim_autotest.bridge_vfs import _absolute_path, _data_path

    saved = saved_profiles.export(args.instance, profiles=[args.profile])
    index = profile_layers.build(saved, view='vfs')
    expected = {row['path'].casefold(): row for row in index.project(args.profile)}
    if not index.complete or not expected:
        raise ValueError('A complete non-empty projection is required')
    absent = {_data_path(p).casefold() for p in args.absent}
    if expected.keys() & absent:
        raise ValueError('An absence control is present in the projection')
    paths = [r['path'] for r in expected.values()] + sorted(absent)
    counts, examples = Counter(), []
    reference = None

    def sample(**selection):
        nonlocal reference
        result = sample_http(saved, args.profile, args.port, args.token_file, **selection)
        identity = result['snapshot'], result['events']
        if reference is not None and identity != reference:
            raise ValueError('Profile, session or event cursor changed between samples')
        reference = identity
        return result

    for offset in range(0, len(paths), 2048):
        result = sample(paths=paths[offset:offset + 2048])
        for row in result['files']:
            target = expected.get(row['path'].casefold())
            if row['status'] == 'native-unavailable':
                reason = row['status']
            elif target is None:
                reason = 'unexpected-presence' if row['status'] != 'not-found' else None
            elif row['status'] != 'loose-file':
                reason = row['status']
            elif row['origins'] != target['expectedOrigins'] or row['winner'] != target['expectedOrigins'][0]:
                reason = 'origin-chain'
            elif _absolute_path(row['real']) != _absolute_path(target['providers'][0]['path']):
                reason = 'physical-winner'
            else:
                reason = None
            if reason:
                counts[reason] += 1
                if len(examples) < 8:
                    examples.append(dict(path=row['path'], reason=reason))
        if not result['complete']:
            counts['incomplete-batch'] += 1
    inventories = [inventory(path, expected) for path in args.inventory]
    differences = result['activationDifferences']
    ok = not counts and not any(differences.values()) and all(not any(r.values()) for r in inventories)
    hashes = None
    if ok and args.hash_up_to_mib:
        verified = 0
        for pins in pin_batches(expected.values(), args.hash_up_to_mib * 1024**2):
            if not sample(pins=pins)['complete']:
                raise ValueError('Incomplete verification')
            verified += len(pins)
        hashes = dict(verified=verified, skippedLarger=len(expected) - verified, limitMiB=args.hash_up_to_mib)
    index.recheck()
    return dict(profile=args.profile, paths=len(expected), absent=len(absent),
                contested=sum(len(r['providers']) > 1 for r in expected.values()),
                activationDifferences=differences, mismatches=counts, examples=examples,
                inventories=inventories, hashes=hashes, matched=ok, atomic=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--instance', type=Path, required=True)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--autotest', type=Path, help='Trusted directory containing skyrim_autotest')
    parser.add_argument('--inventory', type=Path, action='append', default=[], help='Existing full /vfsexport CSV')
    parser.add_argument('--absent', action='append', default=[], help='Negative control relative to Data')
    parser.add_argument('--hash-up-to-mib', type=int, default=0, help='Verify loose file hashes up to this size (0 disables)')
    args = parser.parse_args()
    if args.hash_up_to_mib < 0:
        parser.error('Expected a nonnegative hash limit')
    if args.autotest:
        sys.path.insert(0, str(args.autotest.resolve()))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'main'))
    try:
        result = compare(args)
    except (ImportError, OSError, ValueError, RuntimeError, HTTPException, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result['matched'] else 1


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.exit(main())

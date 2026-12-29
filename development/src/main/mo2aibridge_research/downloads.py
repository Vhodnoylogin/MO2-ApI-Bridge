"""Join shared MO2 download state to per-instance installation evidence, without extracting files."""
from collections import defaultdict
from pathlib import Path
import re
import stat

from . import saved_profiles
from .profile_layers import PinnedInputs, _installed, _redirected


def metadata(raw, keys, *, pairs=False):
    """Read only the requested MO2 fields. Never return URLs, credentials or free-form notes."""
    fields, rows = {}, {}
    section = 'general'
    for line in (raw or b'').decode('utf-8-sig', 'replace').splitlines():
        if line.startswith('['):
            section = line.strip().casefold()[1:-1]
            continue
        key, sep, value = line.partition('=')
        if not sep:
            continue
        if section == 'general' and key in keys:
            fields[key] = value.strip().strip('"')
        elif pairs and section == 'installedfiles':
            if key == 'size' or re.fullmatch(r'[1-9][0-9]*\\(modid|fileid)', key):
                rows[key] = value.strip()
    return fields, rows


def _id(value):
    if value and value.isascii() and value.isdecimal() and len(value) <= 10:
        return int(value) or None


def _pairs(rows):
    """Do not infer a native QSettings array size from orphan keys in legacy metadata."""
    size = _id(rows.get('size')) or 0
    if not rows or rows == {'size': '0'}:
        return [], 'absent'
    if not size or len(rows) != 2 * size + 1:
        return [], 'incomplete'
    result = []
    for i in range(1, size + 1):
        pair = [_id(rows.get(f'{i}\\{key}')) for key in ('modid', 'fileid')]
        if not all(pair):
            return [], 'incomplete'
        result.append(pair)
    return result, 'recorded'


def _read(pins, path, issues, *, mod=False):
    keys = ('modid', 'installationFile') if mod else ('modID', 'fileID', 'installed', 'uninstalled', 'paused', 'removed')
    try:
        digest, _, raw = pins.read_input(path, limit=2 << 20)
        fields, rows = metadata(raw, keys + ('gameName', 'version', 'repository'), pairs=mod)
        if any('\ufffd' in s for s in fields.values()):
            raise ValueError('Invalid metadata text')
        if mod:
            fields['installedFiles'], fields['identityState'] = _pairs(rows)
        return fields, digest
    except (ValueError, OSError):
        issues.append(dict(path=str(path), reason='metadata-unreadable'))
        return None, None


def _mods(saved, pins, installed, issues):
    states = defaultdict(dict)
    for profile in saved['profiles']:
        doc = profile['documents']['modlist.txt']
        for row in doc['rows']:
            if row.get('marker') in ('+', '-'):
                states[row['name'].casefold()][profile['profile']] = row['marker'] == '+'
    for name in sorted(installed['directories'], key=str.casefold):
        if name.casefold().endswith(('_separator', '.mohidden')):
            continue
        path = Path(installed['path'], name, 'meta.ini')
        meta, digest = _read(pins, path, issues, mod=True)
        if digest:
            yield dict(mod=name, installationFile=meta.get('installationFile'), modId=_id(meta.get('modid')),
                       identityState=meta['identityState'],
                       installedFiles=meta['installedFiles'], version=meta.get('version'),
                       gameName=meta.get('gameName'), repository=meta.get('repository'), metaSha256=digest,
                       enabled={r['profile']: states[name.casefold()].get(r['profile']) for r in saved['profiles']})


def _basename(mod):
    return (mod['installationFile'] or '').replace('\\', '/').split('/')[-1].casefold()


def _association(archive, mod):
    # The same Nexus page may contain several independent components (e.g. binaries and SDK).
    pair = [archive['modId'], archive['fileId']]
    named = _basename(mod) == archive['archive'].casefold()
    match = pair in mod['installedFiles']
    foreign = any(archive[k] and mod[k] and archive[k].casefold() != mod[k].casefold()
                  for k in ('gameName', 'repository'))
    if foreign or (named and not match and (
            (all(pair) and mod['installedFiles']) or (pair[0] and mod['modId'] and pair[0] != mod['modId']))):
        return 'conflict' if named or match else None
    if named:
        return 'nameAndIds' if match else 'nameOnly'
    return 'idsOnly' if match else 'sameMod'


def _inventory(folder, selected):
    result = {}
    for path in saved_profiles._local(folder).iterdir():
        if path.suffix.lower() not in ('.zip', '.7z', '.rar'):
            continue
        key = path.name.casefold()
        if selected is not None and key not in selected:
            continue
        if key in result:
            raise ValueError('Ambiguous archive filename')
        info = path.lstat()
        regular = stat.S_ISREG(info.st_mode) and not _redirected(info)
        result[key] = (path, regular, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    return result


def _archive(path, size, pins, issues, hash_file):
    sidecar = path.with_name(path.name + '.meta')
    meta, digest = _read(pins, sidecar, issues)
    state = 'downloaded'
    hidden = None
    if meta is None:
        meta, state = {}, 'unknown'
    else:
        flags = {k: meta.get(k, 'false').lower() for k in ('paused', 'uninstalled', 'installed', 'removed')}
        if any(v not in ('true', 'false', '1', '0') for v in flags.values()):
            issues.append(dict(path=str(sidecar), reason='unexpected-flag'))
            state = 'unknown'
        else:
            active = [k for k, v in flags.items() if v in ('true', '1')]
            hidden = 'removed' in active
            state = next((k for k in active if k != 'removed'), state)
    sha = pins.read_input(path, limit=size, crc_only=True)[0] if hash_file else None
    return dict(archive=path.name, bytes=size, sha256=sha, sidecarSha256=digest,
                downloadState=state, hidden=hidden, modId=_id(meta.get('modID')), fileId=_id(meta.get('fileID')),
                version=meta.get('version'), gameName=meta.get('gameName'), repository=meta.get('repository'))


def report(saved, archives=None):
    """List metadata or hash selected archives. Only open entries enumerated under the configured roots."""
    folder = Path(saved['paths']['downloads'])
    selected = None if archives is None else {s.casefold(): s for s in archives}
    files = _inventory(folder, selected)
    pins, issues = PinnedInputs(), []
    installed = _installed(saved['paths']['mods'], issues)
    mods = list(_mods(saved, pins, installed, issues))
    names, by_id = defaultdict(list), defaultdict(list)
    for i, mod in enumerate(mods):
        names[_basename(mod)].append(i)
        for ident in {mod['modId'], *(p[0] for p in mod['installedFiles'])} - {None}:
            by_id[ident].append(i)
    rows, digests = [], defaultdict(list)
    for key in (selected if selected is not None else sorted(files)):
        if key not in files or not files[key][1]:
            name = files[key][0].name if key in files else selected[key]
            issues.append(dict(archive=name, reason='unsafe-archive' if key in files else 'not-found'))
            continue
        path, _, _, _, size, _ = files[key]
        row = _archive(path, size, pins, issues, selected is not None)
        links = []
        for i in sorted(set(names[key] + by_id[row['modId']])):
            evidence = _association(row, mods[i])
            if evidence:
                links.append(dict(evidence=evidence, **mods[i]))
        linked = any(m['evidence'] in ('nameAndIds', 'nameOnly') for m in links)
        uncertain = not linked and any(m['evidence'] in ('conflict', 'idsOnly') for m in links)
        mismatch = None if uncertain or row['downloadState'] in ('paused', 'unknown') else (
            linked != (row['downloadState'] == 'installed'))
        row.update(matches=links, nameLinked=linked, statusMismatch=mismatch)
        rows.append(row)
        if row['sha256']:
            digests[row['sha256']].append(path.name)
    pins.recheck()
    if files != _inventory(folder, selected) or installed != _installed(saved['paths']['mods'], []):
        raise ValueError('Downloads or installed directories changed')
    saved_profiles.recheck(saved)
    return dict(schema='mo2-bridge/downloads/1', source='saved', liveVerified=False,
                game=saved['game'], paths=saved['paths'], profiles=[p['profile'] for p in saved['profiles']],
                complete=saved['complete'] and not issues, issues=issues, archives=rows,
                incompleteIdentities=[m['mod'] for m in mods if m['identityState'] == 'incomplete'],
                identicalArchives=[group for group in digests.values() if len(group) > 1])

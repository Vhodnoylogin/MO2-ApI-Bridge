"""Read MO2's saved order documents without importing the plugin or opening a server."""
from collections import Counter
import configparser
from hashlib import sha256
import json
import locale
import os
from pathlib import Path
import re
import tempfile

import skyrim_autotest
from skyrim_autotest import copied_profile, profile_inputs
from skyrim_autotest.connection import _qt
from skyrim_autotest.root_builder import _safe

SCHEMA = 'mo2-bridge/saved/1'


def _local(path):
    if path.drive.startswith('\\\\'):
        raise ValueError('Use a local MO2 instance, not a network or device path')
    return _safe(path).resolve()


def _read(path):
    if not _local(path).is_file():
        raise ValueError('Expected a regular file: ' + str(path))
    limit = 4 * 1024 * 1024
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Input exceeds 4 MiB: ' + str(path))
    return raw


def _setting(value):
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    # QSettings escapes non-ASCII bytes of a QByteArray as UTF-8 hex.
    # A doubled slash before a literal x must stay a slash.
    if value.startswith('@ByteArray(') and value.endswith(')') and '\\x' in value:
        def unescape(match):
            return bytes([int(match[1], 16)]) if match[1] else match[0][1:]
        data = re.sub(rb'\\x([a-fA-F0-9]{1,2})|\\[\\"]', unescape, value[11:-1].encode('utf-8'))
        return data.decode('utf-8')
    return _qt(value)


def layout(instance):
    """Read just the instance paths. Autotest discover() also requires a launchable setup."""
    root = _local(instance.absolute())
    raw = _read(root / 'ModOrganizer.ini')
    settings = configparser.ConfigParser(interpolation=None, strict=False, delimiters=('=',))
    try:
        settings.read_string(raw.decode('utf-8-sig'))
    except configparser.Error:
        raise ValueError('Invalid ModOrganizer.ini') from None

    def read(section, key):
        return _setting(settings.get(section, key, fallback=''))

    base = _local(Path((read('Settings', 'base_directory') or str(root)).replace('%BASE_DIR%', str(root))))
    paths = dict(instance=root, base=base)
    for key, directory in [('profiles', 'profiles'), ('mod', 'mods'), ('overwrite', 'overwrite'),
                           ('download', 'downloads')]:
        value = read('Settings', key + '_directory') or directory
        paths[directory] = _local(base / value.replace('%BASE_DIR%', str(base)))
    game = read('General', 'gamePath')
    if game:
        paths['game'] = _local(Path(game))
    return dict(paths={k: str(v) for k, v in paths.items()}, iniSha256=sha256(raw).hexdigest(),
                game=read('General', 'gameName'), selectedProfile=read('General', 'selected_profile'))


def _profiles(root, requested):
    names = sorted((p.name for p in root.iterdir() if p.is_dir()), key=str.casefold)
    if not names or len({n.casefold() for n in names}) != len(names):
        raise ValueError('Missing or ambiguous profile directories')
    if requested:
        missing = set(requested) - set(names)
        if missing:
            raise ValueError('Unknown profile: ' + ', '.join(sorted(missing)))
        names = [name for name in names if name in requested]
    return [_local(root / name) for name in names]


def _document(name, raw):
    if raw is None:
        return dict(status='missing', rows=[])
    doc = dict(status='present', bytes=len(raw), sha256=sha256(raw).hexdigest(), rows=[])
    # A legacy plugins.txt can use the Windows system code page. Never substitute
    # replacement characters in a plugin identity.
    encodings = ['utf-8-sig']
    if name == 'plugins.txt' and not raw.startswith(b'\xef\xbb\xbf'):
        encodings.append(locale.getencoding())
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return dict(doc, status='partial', error='undecodable')
    doc['encoding'] = encoding
    seen = set()
    for line in text.splitlines():
        if not line:
            doc['rows'].append(dict(text=line))
            continue
        try:
            # The same grammar as Autotest, but preserve unfamiliar rows for inspection.
            _, marker, item = copied_profile._rows(line.encode('utf-8'), mods=name == 'modlist.txt')[0]
            if item is None:
                doc['rows'].append(dict(text=line))
                continue
            if item.casefold() in seen or marker + item != line or (name == 'loadorder.txt' and marker):
                raise ValueError('Duplicate name or unexpected marker')
            seen.add(item.casefold())
            doc['rows'].append(dict(name=item, marker=marker))
        except (ValueError, IndexError):
            doc['rows'].append(dict(text=line, unknown=True))
            doc['status'] = 'partial'
    return doc


def _plugins(documents, game):
    """Keep saved stars, inferred primaries and uncertain state separate."""
    defaults = set()
    if game in ('Skyrim Special Edition', 'Skyrim VR'):
        defaults.update(copied_profile._IMPLICIT_SE_MASTERS)
    if game == 'Skyrim VR':
        defaults.add('skyrimvr.esm')
    creations = {row['name'].split(': ', 1)[1].casefold()
                 for row in documents['modlist.txt']['rows']
                 if row.get('marker') == '*' and row['name'].startswith('Creation Club: ')}
    rows = {}
    for file, field in [('loadorder.txt', 'loadOrderLine'), ('plugins.txt', 'pluginsLine')]:
        for line, entry in enumerate(documents[file]['rows'], 1):
            if 'name' not in entry:
                continue
            name = entry['name']
            row = rows.setdefault(name.casefold(), dict(plugin=name, marker=None))
            row[field] = line
            if file == 'plugins.txt':
                row['marker'] = entry['marker']
    for key, row in rows.items():
        implicit = key in defaults or (game == 'Skyrim Special Edition' and Path(key).stem in creations)
        marker = row['marker']
        if marker == '*':
            state = 'starred'
        elif marker is None and implicit and documents['plugins.txt']['status'] == 'present':
            state = 'implicit'
        elif marker == '' and defaults and not implicit:
            state = 'unstarred'
        else:
            state = 'unknown'
        row['state'] = state
    return list(rows.values())


def _orders(path):
    # Autotest requires a modlist for launch. An incomplete profile is still
    # useful for research: retain its remaining documents and recheck absence.
    if _local(path / 'modlist.txt').exists():
        return profile_inputs.order_documents(path)
    return {name: _read(path / name) for name in copied_profile.FILES if _local(path / name).exists()}


def _profile(path, game):
    raw = _orders(path)
    docs = {name: dict(path=str(path / name), **_document(name, raw.get(name))) for name in copied_profile.FILES}
    plugins = _plugins(docs, game)
    return dict(profile=path.name, documents=docs, plugins=plugins,
                pluginCounts=dict(Counter(row['state'] for row in plugins)),
                complete=all(doc['status'] == 'present' for doc in docs.values()))


def recheck(saved):
    """Recheck raw order pins and profile selection after an external analysis."""
    directories = _profiles(_local(Path(saved['paths']['profiles'])), saved.get('profileFilter'))
    if [path.name for path in directories] != [record['profile'] for record in saved['profiles']]:
        raise ValueError('Profile list changed during export')
    for path, record in zip(directories, saved['profiles'], strict=True):
        pins = {name: doc['sha256'] for name, doc in record['documents'].items() if 'sha256' in doc}
        if 'modlist.txt' in pins:
            profile_inputs.pinned_order_documents(path, pins)
        elif pins != {name: sha256(raw).hexdigest() for name, raw in _orders(path).items()}:
            raise ValueError('Incomplete profile changed during export: ' + path.name)
    info = layout(Path(saved['paths']['instance']))
    if (any(saved.get(key) != value for key, value in info.items())
            or _profiles(Path(info['paths']['profiles']), saved.get('profileFilter')) != directories):
        raise ValueError('MO2 configuration or profile list changed during export')


def export(instance, output=None, *, profiles=None, expected_roots=None):
    """Return saved evidence only after rechecking the same instance and order pins."""
    info = layout(instance)
    paths = {k: Path(v) for k, v in info['paths'].items()}
    if expected_roots is not None and any(paths.get(k) != Path(v) for k, v in expected_roots.items()):
        raise ValueError('Saved paths differ from the active MO2 instance')
    if output is not None:
        output = _local(output.absolute())
        if output.exists() or any(output.resolve().is_relative_to(p.resolve()) for p in paths.values()):
            raise ValueError('Choose a new output directory outside the instance, game and configured roots')
    directories = _profiles(paths['profiles'], profiles)
    records = [_profile(p, info['game']) for p in directories]
    result = dict(schema=SCHEMA, source='saved', atomic=False, **info,
                  autotestVersion=skyrim_autotest.__version__, profiles=records,
                  complete=all(record['complete'] for record in records))
    if profiles:
        result['profileFilter'] = [p.name for p in directories]
    recheck(result)
    if output is not None:
        with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
            stage = Path(temporary) / 'export'
            stage.mkdir()
            (stage / 'saved.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            os.rename(stage, output)
    return result

# -*- coding: utf-8 -*-
r"""Build the release archive of the plugin.

Why a separate step. The development layout is a junction, or `xcopy /E` of the whole package
folder, and for a release neither will do: beside the code live the token file, the log and the
settings the plugin creates on every start, plus `__pycache__` from every import. Recursive
copying does not tell them apart, so a stranger's token, a stranger's log with the author's own
paths, and frozen settings - including paths to a 7-Zip another person may not have - end up in
the archive. `.gitignore` does not save you here: it is about git, not about copying files.

So this script lists what SHIPS rather than what is excluded. A forgotten file then means "did
not make it into the archive" instead of "somebody else's file did": the price of the first
mistake is a bug report, the price of the second is a leak.

The folder inside the archive is named after the name MO2 knows the plugin by (PLUGIN_ID), not
after what it is called in the repository: Python takes the package name from the folder name,
and `plugin_mo2aibridge` would yield a package MO2 does not look for.

    python development/tools/pack.py [where] [--seven-zip <path to 7z.exe>]

With no argument the archive lands in `target/release/` in the repository root. There are no machine-specific
paths here: the root is derived from this file's location, and the version and name come from
the plugin itself.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import zipfile

ROOT = str(Path(__file__).resolve().parents[2])
SOURCE_ROOT = os.path.join(ROOT, 'development', 'src', 'main')

# What ships. Everything else does not, however useful it may look.
SHIP_SUFFIX = ('.py',)
SHIP_EXACT = ('API.md',)
GUIDES = Path(ROOT, 'development', 'docs', 'plugin')
LOCALE_DIR = 'locale'
BUILD_MODULE = '_build.py'


def find_package():
    """Select the MO2 plugin explicitly from the two products in src/main."""
    return os.path.join(SOURCE_ROOT, 'plugin_mo2aibridge')


def checked_mode(path):
    """Do not package bytes reached through symlinks or Windows reparse points."""
    entry = os.lstat(path)
    if (stat.S_ISLNK(entry.st_mode)
            or getattr(entry, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise SystemExit('linked package entry: %s' % path)
    return entry.st_mode


def source_bytes(path):
    """Read an archive input without following links in the source tree."""
    for folder in reversed(path.relative_to(ROOT).parents):
        if not stat.S_ISDIR(checked_mode(Path(ROOT, folder))):
            raise SystemExit('invalid source directory: %s' % folder)
    if not stat.S_ISREG(checked_mode(path)):
        raise SystemExit('invalid source file: %s' % path)
    return path.read_bytes()


def documents():
    """The installed guides link to siblings instead of repository paths."""
    result = {'LICENSE': source_bytes(Path(ROOT, 'LICENSE'))}
    for name in ('README.md', 'README.ru.md'):
        guide = source_bytes(GUIDES / name)
        result[name] = (guide.replace(b'](../../src/main/plugin_mo2aibridge/API.md', b'](API.md')
                        .replace(b'](../../../LICENSE)', b'](LICENSE)'))
    return result


def plugin_id_and_version(pkg):
    """The MO2 name and the version number - from the plugin itself, by reading __init__.py.

    By reading and not by importing: an import would pull in PyQt6 and mobase, which do not
    exist outside the manager's process, and building would only be possible from inside MO2.
    """
    init_file = os.path.join(pkg, '__init__.py')
    if not stat.S_ISDIR(checked_mode(pkg)) or not stat.S_ISREG(checked_mode(init_file)):
        raise SystemExit('invalid package folder or __init__.py: %s' % pkg)
    with open(init_file, encoding='utf-8') as fh:
        text = fh.read()
    out = {}
    for line in text.split(chr(10)):
        for key in ('PLUGIN_ID', '__version__'):
            if line.startswith(key):
                out[key] = line.split('=', 1)[1].strip().strip('"').strip("'")
    if not out.get('PLUGIN_ID') or not out.get('__version__'):
        raise SystemExit('PLUGIN_ID and __version__ were not found in __init__.py')
    return out['PLUGIN_ID'], out['__version__']


def collect_locale(pkg, settings_name):
    """Select direct JSON sections of each language, the layout Catalog reads."""
    locale = os.path.join(pkg, LOCALE_DIR)
    if not stat.S_ISDIR(checked_mode(locale)):
        raise SystemExit('invalid locale folder: %s' % locale)
    take, leave = [], []
    for language in sorted(os.listdir(locale)):
        directory = os.path.join(locale, language)
        if not stat.S_ISDIR(checked_mode(directory)):
            leave.append(os.path.join(LOCALE_DIR, language))
            continue
        for name in sorted(os.listdir(directory)):
            relative = os.path.join(LOCALE_DIR, language, name)
            normalized = name.casefold()
            if (normalized.endswith('.json') and normalized != settings_name
                    and stat.S_ISREG(checked_mode(os.path.join(directory, name)))):
                take.append(relative)
            else:
                leave.append(relative)
    return take, leave


def collect(pkg, plugin_id=None):
    """The package files that ship, as paths relative to the package. Returns (taken, left)."""
    if plugin_id is None:
        plugin_id, _version = plugin_id_and_version(pkg)
    settings_name = plugin_id.casefold() + '-config.json'
    take, leave = [], []
    for name in sorted(os.listdir(pkg)):
        full = os.path.join(pkg, name)
        if name == LOCALE_DIR:
            sections, excluded = collect_locale(pkg, settings_name)
            take.extend(sections)
            leave.extend(excluded)
        elif name in SHIP_EXACT or name.endswith(SHIP_SUFFIX):
            if not stat.S_ISREG(checked_mode(full)):
                raise SystemExit('invalid runtime file: %s' % full)
            take.append(name)
        else:
            leave.append(name)
    return take, leave


def write_7z(output, name, folder, files, seven):
    """Write only the supplied files. Never scan the destination or a live installation."""
    with tempfile.TemporaryDirectory(dir=output, prefix='.bridge-pack-') as tmp:
        for key, data in files.items():
            dest = Path(tmp, folder, key)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        subprocess.run([seven, 'a', '-t7z', '-mx=7', '-mmt=1', '-mtc=off', '-mta=off',
                        '-mtm=off', '-bso0', name, folder.split('/')[0]], cwd=tmp, check=True)
        subprocess.run([seven, 't', '-bso0', name], cwd=tmp, check=True)
        Path(tmp, name).replace(output / name)
    return output / name


def main(out_dir, seven=None):
    pkg = find_package()
    plugin_id, version = plugin_id_and_version(pkg)
    take, leave = collect(pkg, plugin_id)
    if any(name.casefold() == BUILD_MODULE for name in take):
        raise SystemExit('%s is generated by the packer' % BUILD_MODULE)

    files = {name.replace(os.sep, '/'): Path(pkg, name).read_bytes() for name in take}
    files.update(documents())
    # All base-package members are text. Ignore Git checkout line-ending preferences.
    files = {name: data.replace(b'\r\n', b'\n') for name, data in files.items()}
    manifest = [(name, hashlib.sha256(content).hexdigest())
                for name, content in sorted(files.items())]
    payload = json.dumps(manifest, ensure_ascii=False, separators=(',', ':'))
    build_sha256 = hashlib.sha256(payload.encode('utf-8')).hexdigest()
    files[BUILD_MODULE] = ('BUILD_SHA256 = %r\n' % build_sha256).encode('utf-8')

    if seven:
        result = write_7z(Path(out_dir), f'{plugin_id}-{version}.7z', plugin_id, files, seven)
        print(hashlib.sha256(result.read_bytes()).hexdigest(), result)
        return 0

    archive = os.path.join(out_dir, '%s-%s.zip' % (plugin_id, version))
    # Complete the new ZIP on the same filesystem before replacing the old one.
    with tempfile.TemporaryDirectory(prefix='.bridge-pack-', dir=out_dir) as scratch:
        temporary_archive = os.path.join(scratch, os.path.basename(archive))
        with zipfile.ZipFile(temporary_archive, 'w') as zf:
            for name, content in sorted(files.items()):
                info = zipfile.ZipInfo(plugin_id + '/' + name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                zf.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
        os.replace(temporary_archive, archive)

    take = sorted(files)
    print('archive: %s' % archive)
    print('folder inside the archive: %s%s  (the name MO2 knows the plugin by)'
          % (plugin_id, os.sep))
    print()
    print('taken (%d):' % len(take))
    for name in take:
        print('  %s' % name)
    if leave:
        print()
        print('left behind (%d) - outside the runtime package:' % len(leave))
        for name in leave:
            print('  %s' % name)
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Package MO2 ApI Bridge as ZIP or 7z.')
    parser.add_argument('target', nargs='?', type=Path, default=Path(ROOT, 'target', 'release'))
    parser.add_argument('--seven-zip', help='Use this 7z executable to build a 7z instead of ZIP')
    args = parser.parse_args()
    args.target.mkdir(exist_ok=True, parents=True)
    raise SystemExit(main(args.target, args.seven_zip))

"""Find an installed Windows CPython without starting a process during discovery."""
import os
from pathlib import Path
import re

from . import peinfo


def _registered():
    """PEP 514, standard CPython only. Never run a launcher or a Store alias."""
    try:
        import winreg
    except ImportError:
        return
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r'Software\Python\PythonCore') as core:
                for index in range(winreg.QueryInfoKey(core)[0]):
                    try:
                        tag = winreg.EnumKey(core, index)
                        with winreg.OpenKey(core, tag + r'\InstallPath') as key:
                            try:
                                yield winreg.QueryValueEx(key, 'ExecutablePath')[0]
                            except FileNotFoundError:
                                yield str(Path(winreg.QueryValueEx(key, '')[0]) / 'python.exe')
                    except (OSError, TypeError):
                        continue
        except OSError:
            continue


def _candidates():
    yield from _registered()
    roots = []
    default = Path.home() / 'AppData/Local'
    local = Path(os.environ.get('LOCALAPPDATA') or default)
    for root in dict.fromkeys((local, default)):
        roots.extend(((root / 'Programs/Python', 'Python3*'), (root / 'Python', 'pythoncore-3*')))
    if os.environ.get('ProgramFiles'):
        roots.append((Path(os.environ['ProgramFiles']), 'Python3*'))
    for root, pattern in roots:
        if root.is_absolute():
            try:
                for directory in root.glob(pattern):
                    yield str(directory / 'python.exe')
            except OSError:
                continue


def _inspect(value):
    """Check the image and matching runtime files without importing a foreign DLL."""
    if not isinstance(value, str):
        return None
    path = Path(value)
    if not path.is_absolute() or path.drive.startswith('\\') or path.name.lower() != 'python.exe':
        return None
    try:
        exe = path.resolve(strict=True)
        if (exe.drive.startswith('\\') or exe.name.lower() != 'python.exe'
                or 'windowsapps' in (s.lower() for s in exe.parts)
                or not exe.is_file() or not 0 < exe.stat().st_size <= 1024 * 1024):
            return None
        image = peinfo.headers(exe.read_bytes(), dll=False)
        if image['architecture'] != 'x64':
            return None
        for name in image['imports']:
            match = re.fullmatch(r'python3([1-9][0-9])t?\.dll', name.lower())
            if match and int(match[1]) >= 11 and (exe.parent / name).is_file():
                if (exe.parent / 'Lib/encodings/__init__.py').is_file():
                    return int(match[1]), exe
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def find(setting):
    """Only a local configuration can override discovery. An invalid override fails closed."""
    if setting != '':
        return _inspect(setting)
    paths = dict.fromkeys(value for value in _candidates() if isinstance(value, str))
    valid = filter(None, map(_inspect, paths))
    return max(valid, key=lambda entry: entry[0], default=None)

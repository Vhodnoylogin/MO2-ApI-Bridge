"""File-local MO2 settings. Keep registry fallbacks and writes out of observations."""
import os

from .base import setting_bool


def ini(path):
    from PyQt6.QtCore import QSettings
    settings = QSettings(path, QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    return settings


def download_flags(settings):
    """Unknown is distinct from False even for malformed, non-empty Qt strings."""
    return setting_bool(settings.value('installed')), setting_bool(settings.value('uninstalled', False))


def installed_file_rows(metadata, limit, *, declared=None, default=None):
    """Read the native array with a bounded count, restoring the caller's QSettings scope."""
    count = metadata.beginReadArray('installedFiles')
    try:
        if declared is not None and count != declared:
            raise ValueError('installed-files-invalid')
        if count > limit:
            raise OverflowError('installed-file-limit')
        rows = []
        for index in range(count):
            metadata.setArrayIndex(index)
            rows.append({'modId': metadata.value('modid', default),
                         'fileId': metadata.value('fileid', default)})
        return rows
    finally:
        metadata.endArray()


def installed_file_metadata(path, limit):
    """Read only the bounded native source-ID array; never inspect payload or downloads."""
    if not path or not os.path.isfile(os.path.join(path, 'meta.ini')):
        return None, 'native-metadata-unavailable'
    try:
        metadata = ini(os.path.join(path, 'meta.ini'))
        if metadata.status() != metadata.Status.NoError:
            return None, 'native-metadata-unreadable'
        if not metadata.contains('installedFiles/size'):
            return None, 'installed-files-unavailable'
        declared = metadata.value('installedFiles/size')
        if isinstance(declared, bool) or not isinstance(declared, (int, str)):
            return None, 'installed-files-invalid'
        declared = int(declared)
        if declared < 0 or declared > max(0, limit):
            return None, 'installed-files-limit'
        try:
            rows = installed_file_rows(metadata, limit, declared=declared)
        except ValueError:
            return None, 'installed-files-invalid'
        if metadata.status() != metadata.Status.NoError:
            return None, 'native-metadata-unreadable'
        return rows, None
    except Exception:
        return None, 'native-metadata-unavailable'

"""Read the pinned MO2 list shapes without depending on the current UI filter."""
from typing import NamedTuple


UI_VERSIONS = ('2.5.2', '2.5.2.0')


class NativeList(NamedTuple):
    name: str
    columns: int
    max_proxies: int

    def view(self, window, object_name):
        from PyQt6.QtWidgets import QTreeView
        views = window.findChildren(QTreeView, object_name)
        if len(views) == 1 and views[0].metaObject().className() == self.name + 'View':
            return views[0]

    def source(self, view):
        from PyQt6.QtCore import QAbstractProxyModel
        model = view.model()
        seen = {}
        while isinstance(model, QAbstractProxyModel):
            if id(model) in seen or len(seen) >= self.max_proxies:
                return None
            seen[id(model)] = model  # Keep Qt wrappers alive until traversal ends.
            model = model.sourceModel()
        if (model is not None and model.metaObject().className() == self.name
                and model.columnCount() == self.columns):
            return model


MODS = NativeList('ModList', 11, 3)
DOWNLOADS = NativeList('DownloadList', 8, 8)

# DownloadList::data has no text for DOWNLOADING (progress delegate) or NOFETCH
# (final rename). Keep both busy and refuse ambiguous translated labels.
COMPLETE = ('Downloaded', 'Installed', 'Uninstalled')
_STATES = {
    'active': ('Started', 'Pausing', 'Canceling', 'Fetching Info'),
    'pending': ('Pending',),
    'paused': ('Paused',),
    'failed': ('Error', 'Canceled'),
    **{text: (text,) for text in COMPLETE},
}


def download_model(organizer, window, *, error=ValueError):
    """Resolve only the exact native MO2 2.5.2 download controls/model.

    The source row indexes IDownloadManager.downloadPath. Display names may
    come from metadata and do not identify an archive.
    """
    if organizer.appVersion().canonicalString() not in UI_VERSIONS:
        raise error('unsupported-download-ui-version')
    if window is None or window.metaObject().className() != 'MainWindow':
        raise error('download-window-unavailable')
    view = DOWNLOADS.view(window, 'downloadView')
    if view is None:
        raise error('download-controls-unavailable')
    model = DOWNLOADS.source(view)
    if model is None:
        raise error('download-model-unavailable')
    return view, model


def download_labels(translate):
    result = {None: 'active', '': 'active'}
    for category, texts in _STATES.items():
        for text in texts:
            label = translate(DOWNLOADS.name, text)
            if result.setdefault(label, category) != category:
                result[label] = 'unknown'
    return result

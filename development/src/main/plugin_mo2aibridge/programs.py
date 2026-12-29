"""Read MO2's active instance, including entries hidden from the launch combo."""
import os

from . import mo2settings
from .base import safe


def _menu(app):
    from PyQt6.QtWidgets import QComboBox, QMainWindow
    for widget in app.topLevelWidgets():
        if isinstance(widget, QMainWindow):
            combo = widget.findChild(QComboBox, 'executablesListBox')
            if combo:
                # Index zero opens the editor.
                titles = [combo.itemText(i) for i in range(1, combo.count())]
                index = combo.currentIndex()
                selected = titles[index - 1] if 0 < index <= len(titles) else None
                return titles, selected if selected and titles.count(selected) == 1 else None
    return None, None


def _saved(path):
    if not path or not os.path.isfile(path):
        return None
    settings = mo2settings.ini(path)
    rows = {}
    for i in range(settings.beginReadArray('customExecutables')):
        settings.setArrayIndex(i)
        title = settings.value('title', '', type=str)
        if not title or title in rows:
            return None
        rows[title] = dict(source='settings', binary=settings.value('binary', '', type=str),
                           arguments=settings.value('arguments', '', type=str),
                           cwd=settings.value('workingDirectory', '', type=str),
                           steamAppID=settings.value('steamAppID', '', type=str),
                           hidden=settings.value('hide', False, type=bool),
                           toolbar=settings.value('toolbar', False, type=bool),
                           ownIcon=settings.value('ownicon', False, type=bool))
    settings.endArray()
    return rows if settings.status() == settings.Status.NoError else None


def data_path():
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication.instance()
    return app.property('dataPath') if app else None


def inventory(organizer, edited=None):
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication.instance()
    root = data_path()
    saved = safe(lambda: _saved(root and os.path.join(root, 'ModOrganizer.ini')))
    visible, selected = safe(lambda: _menu(app), (None, None))
    rows = saved if saved is not None else {}
    game = organizer.managedGame()
    directory = safe(lambda: game.gameDirectory().absolutePath())
    # ExecutablesList::load adds game defaults after the stored entries.
    for exe in safe(lambda: game.executables(), []):
        if exe.isValid() and exe.title() not in rows:
            rows[exe.title()] = dict(source='game', binary=exe.binary().filePath(),
                                     arguments=' '.join(exe.arguments()),
                                     cwd=exe.workingDirectory().path(), steamAppID=exe.steamAppID(),
                                     hidden=False, toolbar=False, ownIcon=True)
    explorer = 'Explore Virtual Folder'
    if visible and explorer in visible and explorer not in rows:
        folder = os.path.join(app.applicationDirPath(), 'explorer++')
        rows[explorer] = dict(source='mo2', binary=os.path.join(folder, 'Explorer++.exe'),
                              arguments='"%s"' % os.path.normpath(game.dataDirectory().absolutePath()),
                              cwd=folder, steamAppID='', hidden=False, toolbar=False, ownIcon=True)
    profile = safe(lambda: organizer.profilePath())
    ini = profile and os.path.join(profile, 'settings.ini')
    settings = mo2settings.ini(ini) if ini and os.path.isfile(ini) else None
    consistent = saved is not None and visible == [k for k, v in rows.items() if not v['hidden']]
    if edited is not None:
        # MO2 flushes its in-memory list on launch or shutdown. Prefer disk
        # again once it reflects the edit, retaining profile-specific settings.
        def signature(row):
            return tuple(row.get(k) for k in ('title', 'arguments', 'steamAppID', 'hidden', 'ownIcon')) + (
                os.path.normcase(row.get('binary', '')), os.path.normcase(row.get('cwd', '')))
        if list(map(signature, edited)) != list(map(signature, [dict(v, title=k) for k, v in rows.items()])):
            rows = {r['title']: dict(r, source='editor', toolbar=r.get('toolbar', False))
                    for r in edited}
            consistent = visible == [k for k, v in rows.items() if not v['hidden']]
    visible_set = set(visible) if visible is not None else None
    # MO2 inserts a translated placeholder when every executable is hidden.
    # Never identify a menu-only label as a registered program.
    if selected not in rows or rows[selected]['hidden']:
        selected = None
    for title in visible or ():
        rows.setdefault(title, dict(source='menu', hidden=False))
    for title, row in rows.items():
        row.update(title=title, visible=title in visible_set if visible_set is not None else None,
                   customOverwrite=None, forcedLibrariesEnabled=None)
        if settings and '/' not in title and '\\' not in title:
            output = settings.value('custom_overwrites/' + title, '', type=str)
            enabled = settings.value('forced_libraries/' + title + '/enabled', True, type=bool)
            if settings.status() == settings.Status.NoError:
                row.update(customOverwrite=output, forcedLibrariesEnabled=enabled)
    return dict(programs=list(rows.values()), gameDirectory=directory,
                settingsAvailable=saved is not None, menuMatches=consistent, selectedProgram=selected)


def resolve(request, catalog):
    from PyQt6.QtCore import QFileInfo
    binary = request['binary']
    path = '/' in binary or '\\' in binary
    rows = catalog['programs']
    if path:
        root = catalog['gameDirectory']
        target = binary if os.path.isabs(binary) else os.path.join(root, binary) if root else None
        target = os.path.normpath(target) if target else None
        info = QFileInfo(target) if target else None
        program = next((r for r in rows if info and r.get('binary')
                        and QFileInfo(r['binary']) == info), None)
        default_dir = os.path.dirname(target) if target else None
    else:
        program = next((r for r in rows if r['title'] == binary), None)
        target = program.get('binary') if program else None
        default_dir = program.get('cwd') if program else None
    inherit = not path and not request['args']
    arguments = (program or {}).get('arguments') if inherit else ' '.join(request['args'])
    cwd = request['cwd'] or default_dir
    exists = os.path.isfile(target) if target and os.path.isabs(target) else None
    return dict(mode='path' if path else 'title', program=program,
                menuMatches=catalog['menuMatches'], mayInheritArguments=inherit,
                effectiveBinary=target, effectiveArguments=arguments, effectiveCwd=cwd,
                binaryExists=exists, targetVerified=False,
                cwdExists=os.path.isdir(cwd) if cwd and os.path.isabs(cwd) else None)


_TEXT = {'binary': 'binary', 'cwd': 'workingDirectory', 'arguments': 'arguments',
         'steamAppID': 'steamAppID'}
_SWITCH = {'hidden': 'hide', 'ownIcon': 'useApplicationIcon', 'forcedLibrariesEnabled': 'forceLoadLibraries'}


def _check_title(title):
    if not isinstance(title, str) or not title.strip() or title != title.strip() or any(
            c in title for c in '/\\\r\n\0'):
        raise ValueError('Invalid program title')


def parse_edit(body):
    action, title, fields = body.get('action'), body.get('title'), body.get('fields', {})
    if action not in ('add', 'update', 'rename', 'remove') or not isinstance(fields, dict):
        raise ValueError('Expected add, update, rename or remove and a fields object')
    _check_title(title)
    if action == 'rename':
        new = body.get('newTitle')
        _check_title(new)
        if fields or title.casefold() == new.casefold():
            raise ValueError('Rename needs a distinct newTitle and no fields')
        return action, title, {'title': new}
    if 'newTitle' in body:
        raise ValueError('newTitle requires rename')
    if (action == 'remove') != (not fields) or (action == 'add' and not fields.get('binary')):
        raise ValueError('Add needs binary, update needs fields, remove takes no fields')
    for key, value in fields.items():
        if key in _SWITCH:
            if type(value) is not bool:
                raise ValueError('Expected boolean: ' + key)
        elif (key not in _TEXT and key != 'customOverwrite') or not isinstance(value, str) or any(
                c in value for c in '\r\n\0'):
            raise ValueError('Invalid program field: ' + key)
        elif key in ('binary', 'cwd') and (value or key == 'binary'):
            if not os.path.isabs(value) or not (os.path.isfile if key == 'binary' else os.path.isdir)(value):
                raise ValueError('Expected existing absolute path: ' + key)
        elif key == 'steamAppID' and value and not (value.isascii() and value.isdigit()):
            raise ValueError('Invalid Steam app ID')
    return action, title, fields


def _profile_values(settings, title):
    values = {}
    for key in settings.allKeys():
        group, _, rest = key.partition('/')
        name, _, suffix = rest.partition('/')
        if group not in ('custom_overwrites', 'forced_libraries') or name.casefold() != title.casefold():
            continue
        if name != title or (group == 'custom_overwrites' and suffix):
            raise ValueError('Ambiguous profile settings')
        values[group, suffix] = settings.value(key)
    return values


def _profile_plan(active, title, new):
    from .profiles import profile_settings
    plan = []
    with os.scandir(os.path.dirname(os.path.normpath(active))) as profiles:
        for entry in profiles:
            if not entry.is_dir():
                continue
            path = os.path.join(entry.path, 'settings.ini')
            if not os.path.isfile(path):
                continue
            settings = profile_settings(os.path.normpath(entry.path))
            settings.sync()
            if _profile_values(settings, new):
                raise ValueError('Destination profile settings exist: ' + entry.name)
            values = _profile_values(settings, title)
            if settings.status() != settings.Status.NoError or (values and not settings.isWritable()):
                raise ValueError('Cannot migrate profile: ' + entry.name)
            if values:
                plan.append((settings, values))
    return plan


def _store(settings, title, values):
    for group in ('custom_overwrites', 'forced_libraries'):
        settings.remove(group + '/' + title)
    for (group, suffix), value in values.items():
        settings.setValue('/'.join(filter(None, (group, title, suffix))), value)
    settings.sync()
    if settings.status() != settings.Status.NoError or _profile_values(settings, title) != values:
        raise OSError('Profile write failed: ' + settings.fileName())


def _commit_rename(button, dialog, active, title, new):
    # MO2 only rewrites the current profile. Stage copies before accepting.
    plan = _profile_plan(active, title, new)
    staged = []
    try:
        for settings, values in plan:
            staged.append(settings)
            _store(settings, new, values)
        button.click()
    finally:
        if not dialog.result():
            for settings in reversed(staged):
                _store(settings, new, {})
    if dialog.result():
        for settings, values in plan:
            if _profile_values(settings, new) != values:
                _store(settings, new, values)
            if _profile_values(settings, title):
                _store(settings, title, {})


def _modify(dialog, action, title, fields, expected, organizer):
    from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialogButtonBox, QLineEdit,
                                 QListWidget, QToolButton)
    def control(cls, name):
        widget = dialog.findChild(cls, name)
        if widget is None:
            raise ValueError('Missing editor control: ' + name)
        return widget

    listing = control(QListWidget, 'list')
    names = [listing.item(i).text() for i in range(listing.count())]
    titles = {n.casefold() for n in names}
    if len(titles) != len(names):
        raise ValueError('Ambiguous executable titles')
    if action == 'add':
        if title.casefold() in titles:
            return dict(applied=False, reason='alreadyExists')
        actions = control(QToolButton, 'add').menu().actions()
        if len(actions) != 3:
            raise ValueError('Unknown executable menu')
        actions[1].trigger()  # EditExecutablesDialog::addEmpty, independent of translation
        if listing.count() != len(names) + 1 or listing.currentRow() != len(names):
            raise ValueError('Cannot create entry')
        control(QLineEdit, 'title').setText(title)
        names.append(title)
    elif title not in names:
        return dict(applied=False, reason='notFound')
    index = names.index(title)
    listing.setCurrentRow(index)
    if listing.currentItem().text() != title or control(QLineEdit, 'title').text() != title:
        raise ValueError('Editor selection mismatch')
    if action == 'rename':
        new = fields['title']
        if new.casefold() in titles:
            return dict(applied=False, reason='alreadyExists')
        control(QLineEdit, 'title').setText(new)
        names[index] = new
    elif action == 'remove':
        control(QToolButton, 'remove').click()
        names.pop(index)
    else:
        if 'steamAppID' in fields:
            control(QCheckBox, 'overwriteSteamAppID').setChecked(bool(fields['steamAppID']))
        for key, value in fields.items():
            if key in _TEXT:
                control(QLineEdit, _TEXT[key]).setText(value)
            elif key in _SWITCH:
                control(QCheckBox, _SWITCH[key]).setChecked(value)
            else:
                mods = control(QComboBox, 'mods')
                if value and mods.findText(value) < 0:
                    raise ValueError('Unknown output mod')
                control(QCheckBox, 'createFilesInMod').setChecked(bool(value))
                mods.setCurrentIndex(mods.findText(value) if value else -1)
    if names != [listing.item(i).text() for i in range(listing.count())]:
        raise ValueError('Editor list mismatch')
    rows = []
    for i, name in enumerate(names):
        listing.setCurrentRow(i)
        if control(QLineEdit, 'title').text() != name:
            raise ValueError('Editor title mismatch')
        row = dict(title=name)
        row.update({key: control(QLineEdit, widget).text() for key, widget in _TEXT.items()})
        row.update({key: control(QCheckBox, widget).isChecked() for key, widget in _SWITCH.items()})
        row['customOverwrite'] = (control(QComboBox, 'mods').currentText()
                                  if control(QCheckBox, 'createFilesInMod').isChecked() else '')
        rows.append(row)
    if action != 'remove':
        for key, value in fields.items():
            actual = rows[index][key]
            if key in ('binary', 'cwd'):
                actual, value = map(os.path.normcase, (actual, value))
            if actual != value:
                raise ValueError('Editor rejected field: ' + key)
    expected()
    buttons = control(QDialogButtonBox, 'buttons')
    button = buttons.button(QDialogButtonBox.StandardButton.Ok)
    if action == 'rename':
        try:
            _commit_rename(button, dialog, organizer.profilePath(), title, new)
        except OSError:
            return dict(applied=None, reason='profileMigrationIncomplete', rows=rows if dialog.result() else None)
    else:
        button.click()
    if not dialog.result():
        return dict(applied=False, reason='editorRejected')
    return dict(applied=True, rows=rows)


def edit(organizer, action, title, fields, expected):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import QApplication, QDialog, QMainWindow, QMessageBox
    app = QApplication.instance()
    if not isinstance(app, QApplication) or app.activeModalWidget():
        return dict(applied=False, reason='editorUnavailable')
    if action in ('remove', 'rename') and (title == 'Explore Virtual Folder' or any(
            e.isValid() and e.title() == title for e in organizer.managedGame().executables())):
        return dict(applied=False, reason='restoredByMO2')
    entries = [(w, w.findChild(QAction, 'actionModify_Executables'))
               for w in app.topLevelWidgets() if isinstance(w, QMainWindow)]
    entries = [(w, a) for w, a in entries if a and a.isEnabled()]
    if len(entries) != 1:
        return dict(applied=False, reason='editorUnavailable')
    owner, command = entries[0]
    existing = app.topLevelWidgets()
    result = dict(applied=False, reason='editorUnavailable')
    timer = QTimer()
    def drive():
        dialog = app.activeModalWidget()
        if not (isinstance(dialog, QDialog) and dialog not in existing and
                dialog.parentWidget() == owner and dialog.objectName() == 'EditExecutablesDialog'):
            return
        timer.stop()
        # MO2 may reject a stale output mod in a nested message box.
        watcher = QTimer()
        def dismiss_error():
            message = app.activeModalWidget()
            if isinstance(message, QMessageBox) and message.parentWidget() == dialog:
                message.reject()
        watcher.timeout.connect(dismiss_error)
        watcher.start(40)
        try:
            result.clear()
            result.update(_modify(dialog, action, title, fields, expected, organizer))
        except Exception as exc:
            result.update(error=exc)
        finally:
            watcher.stop()
            if dialog.isVisible():
                dialog.reject()
    timer.timeout.connect(drive)
    timer.start(20)
    try:
        command.trigger()
    finally:
        timer.stop()
    if 'error' in result:
        raise result['error']
    return result

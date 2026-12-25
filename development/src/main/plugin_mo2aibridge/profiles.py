# -*- coding: utf-8 -*-
"""Profile discovery, settings evidence and changes through MO2's profile manager."""
import os

from . import i18n, nativeui
from .base import Domain, inside, parameters, safe, setting_bool, valid_component

_LOCAL_FLAGS = {'localSaves': 'LocalSaves', 'localSettings': 'LocalSettings'}


def profile_settings(destination):
    from PyQt6.QtCore import QSettings
    path = os.path.join(destination, 'settings.ini')
    if (os.path.realpath(destination) != os.path.abspath(destination)
            or not inside(destination, path) or os.path.islink(path)
            or os.stat(path).st_nlink != 1):
        raise ValueError('Unsafe profile settings path')
    settings = QSettings(path, QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    if settings.status() != QSettings.Status.NoError:
        raise ValueError('Unreadable profile settings')
    return settings


def profile_name(value):
    """A Windows directory component, without silently correcting the caller's name."""
    if not valid_component(value) or value != value.strip():
        raise ValueError(i18n.t('err.profileName', name=value))
    return value


class ProfileOps(Domain):
    def __init__(self, ctx, guard):
        super().__init__(ctx, guard)
        self.rename_native = nativeui.rename
        self.clone_native = nativeui.clone
        self.select_native = nativeui.select

    @staticmethod
    def _names(root):
        with os.scandir(root) as entries:
            return [entry.name for entry in entries if entry.is_dir()]

    def profiles(self, q=None):
        def current():
            profile = self.o.profile()
            return profile.name(), os.path.dirname(profile.absolutePath())
        name, root = self.run_main(current)
        return dict(current=name, profiles=sorted(self._names(root)), path=root)

    def capabilities(self, q=None):
        return {'profileRename': 'nativeQt', 'profileClone': 'nativeQt',
                'profileSelect': 'nativeQt', 'cloneFlags': list(_LOCAL_FLAGS), 'localSaves': 'unavailable',
                'localSettings': 'unavailable', 'rootBuilder': 'unavailable',
                'why': i18n.t('err.profileCapabilities')}

    def _target(self, value):
        profile_name(value)
        root = self.ctx.profiles_root
        matches = [n for n in self._names(root) if n.casefold() == value.casefold()]
        if len(matches) != 1:
            raise ValueError(i18n.t('err.noSuchProfile', profile=value))
        return matches[0], self._path(matches[0])

    def _path(self, name):
        root = self.ctx.profiles_root
        path = os.path.join(root, name)
        if not inside(root, path):
            raise ValueError(i18n.t('err.profilePath', profile=name))
        return path

    def _destination(self, name):
        root = self.ctx.profiles_root
        path = self._path(name)
        if os.path.lexists(path) or any(n.casefold() == name.casefold() for n in os.listdir(root)):
            raise ValueError(i18n.t('err.profileExists', profile=name))
        return path

    def profile(self, q):
        """Observe live flags for the current profile or read an inactive copy's INI."""
        args = parameters(q)
        name = args.get('name')
        if name is not None:
            profile_name(name)

        def current():
            boundary = self.ctx.read_boundary(args)
            if name is not None and name.casefold() != boundary[0].casefold():
                return boundary, None
            profile = self.o.profile()
            flags = {key: safe(lambda: getattr(profile, key + 'Enabled')()) for key in _LOCAL_FLAGS}
            if boundary != self.ctx.read_boundary(args):
                raise ValueError('Profile or Bridge state changed')
            return boundary, flags

        boundary, live = self.run_main(current)
        if live is not None:
            return dict(profile=boundary[0], current=True, source='MO2', **live)
        name, path = self._target(name)
        try:
            flags = self._saved_flags(profile_settings(path))
        except FileNotFoundError:
            flags = dict.fromkeys(_LOCAL_FLAGS)
        if self.run_main(lambda: self.ctx.read_boundary(args)) != boundary:
            raise ValueError('Profile or Bridge state changed')
        return dict(profile=name, current=False, source='settings.ini', **flags)

    def _dialog(self, action, *names):
        action(*names, self.timeout('profileRename'), int(self.cfg.get('profileDialogPollMs')))

    def select(self, body):
        def prepare():
            profile_name(body.get('profile'))
        def work():
            previous = self.ctx.expected(body)
            name, path = self._target(body['profile'])
            if name == previous:
                return {'applied': False, 'reason': 'unchanged', 'current': previous}
            stop = self.danger(body, 'profileSelect')
            if stop:
                return stop
            self._dialog(self.select_native, name)
            actual = self.o.profile().name()
            if actual != name:
                raise RuntimeError(i18n.t('err.profileSelectFailed', profile=name))
            return {'applied': True, 'before': previous, 'current': actual, 'path': path,
                    'undo': {'route': '/profiles/select', 'body': {'profile': previous}}}
        return self.change('profileSelect', work, prepare=prepare,
                           timeout=self.timeout('profileRename') + 5)

    def clone(self, body):
        flags = {k: body[k] for k in _LOCAL_FLAGS if k in body}
        def prepare():
            if any(type(v) is not bool for v in flags.values()):
                raise ValueError('Expected boolean clone settings')
            profile_name(body.get('profile'))
            profile_name(body.get('newName'))
        def work():
            current = self.ctx.expected(body)
            name, source = self._target(body['profile'])
            new = body['newName']
            destination = self._destination(new)
            stop = self.danger(body, 'profileClone')
            if stop:
                return stop
            self._dialog(self.clone_native, name, new)
            if not os.path.isdir(destination) or self.o.profile().name() != current:
                raise RuntimeError(i18n.t('err.profileRenameFailed', profile=name, newName=new))
            if flags:
                try:
                    self._clone_settings(destination, flags)
                except Exception as exc:
                    return dict(applied=False, failed=True, partial=True, created=True,
                                newName=new, error=str(exc), reconciliationRequired=True)
            return {'applied': True, 'profile': name, 'newName': new, 'current': current,
                    'cloneSettings': flags,
                    'fromPath': source, 'toPath': destination, 'created': True,
                    'reversal': {'createdProfile': new, 'createdPath': destination,
                                 'sourceProfile': name, 'sourcePath': source}}
        return self.change('profileClone', work, prepare=prepare,
                           timeout=self.timeout('profileRename') + 5)

    @staticmethod
    def _saved_flags(settings):
        flags = {key: setting_bool(settings.value(field)) for key, field in _LOCAL_FLAGS.items()}
        if settings.status() != settings.Status.NoError:
            raise ValueError('Unreadable profile settings')
        return flags

    def _clone_settings(self, destination, flags):
        # Only the newly created inactive copy. Never invoke destructive MO2 prompts.
        settings = profile_settings(destination)
        for key, value in flags.items():
            settings.setValue(_LOCAL_FLAGS[key], value)
        settings.sync()
        observed = self._saved_flags(settings)
        if any(observed[k] != v for k, v in flags.items()):
            raise ValueError('Clone settings not confirmed')

    def rename(self, body):
        def prepare():
            if not body.get('profile') or not body.get('newName'):
                raise ValueError(i18n.t('err.needProfileRename'))
            profile_name(body['profile'])
            profile_name(body['newName'])

        def work():
            current = self.ctx.expected(body)
            new = body['newName']
            name, src = self._target(body['profile'])
            dst = os.path.join(self.ctx.profiles_root, new)
            card = {'profile': name, 'newName': new, 'current': current,
                    'fromPath': src, 'toPath': dst}
            if name == new:
                card.update(applied=False, reason='unchanged')
                return card
            if name.casefold() == current.casefold():
                card.update(applied=False, reason='activeProfile',
                            why=i18n.t('err.activeProfile', profile=name))
                return card
            self._destination(new)
            stop = self.danger(body, 'profileRename')
            if stop:
                stop.update(card)
                return stop
            self._dialog(self.rename_native, name, new)
            if (os.path.lexists(src) or not os.path.isdir(dst)
                    or self.o.profile().name() != current):
                raise RuntimeError(i18n.t('err.profileRenameFailed', profile=name, newName=new))
            card.update(applied=True, how='mo2ProfileDialog',
                        undo={'route': '/profiles/rename',
                              'body': {'profile': new, 'newName': name}})
            return card
        return self.change('profileRename', work, prepare=prepare,
                           timeout=self.timeout('profileRename') + 5)

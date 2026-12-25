# -*- coding: utf-8 -*-
"""Failure and retry contracts over scratch files; no live MO2 is contacted."""
import os
import sys
from importlib import import_module
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_mo2
fake_mo2.install()
import common
services = import_module(common.NAME + '.services')
i18n = import_module(common.NAME + '.i18n')
base = import_module(common.NAME + '.base')
r = common.Report(common.T('mutation.title'))


def check(key, actual, expected=True):
    r.case(common.T('mutation.' + key), actual, expected)


def make():
    fx = fake_mo2.Fixture()
    svc = services.Services(fx.organizer, run_main=lambda f, timeout=None: f(),
                            docs_path='README.md')
    svc.guard.refusal = lambda *args: None
    return fx, svc


fx, svc = make()
try:
    ml = fx.organizer.modList()
    name = 'Alpha Mod'
    body = {'mod': name, 'active': False}
    before = fx.read_bytes('profiles', 'Claude', 'modlist.txt')
    for accepted, reason in ((False, 'nativeToggleRefused'), (True, 'nativeToggleMismatch')):
        with patch.object(ml, 'setActive', return_value=accepted):
            code, result = svc.ctx.operations.invoke('/toggle', body, svc.toggle)
        check('toggleNoNativeChange',
              (code, result['applied'], result['reason'], result['nativeAccepted'],
               result['active'], result['requestedActive'], result['changed'], result['partial'],
               result['undo'], result['persisted'], result['reconciliationRequired'],
               fx.read_bytes('profiles', 'Claude', 'modlist.txt') == before),
              (500, False, reason, accepted, True, False, False, False, None, False, False, True))

    original_set = ml.setActive
    for throw in (False, True):
        def changed_then_failed(target, active):
            original_set(target, active)
            if throw:
                raise RuntimeError('fixture setter raised after applying')
            return False

        with patch.object(ml, 'setActive', side_effect=changed_then_failed):
            result = svc.toggle(body)
        undo = result['undo']['body']
        check('toggleFailedAfterChange',
              (result['applied'], result['active'], result['changed'], result['partial'],
               result['nativeAccepted'], result['persisted'], result['persistedActive'],
               result['reconciliationRequired'], result['undo']['route'], undo),
              (False, False, True, True, None if throw else False, True, False, True, '/toggle',
               {'mod': name, 'active': True, 'expectedProfile': 'Claude',
                'expectedInstance': svc.ctx.instance_id}))
        check('toggleUndoObserved', (svc.toggle(undo)['applied'],
              fx.read_bytes('profiles', 'Claude', 'modlist.txt') == before), (True, True))

    with patch.object(ml, 'setActive', return_value=True):
        known_active = ml.state(name)
        with patch.object(ml, 'state', side_effect=[known_active, RuntimeError('read failed')]):
            result = svc.toggle(body)
    check('toggleReadbackUnknown',
          (result['applied'], result['reason'], result['profileStillCurrent'], result['active'],
           result['changed'], result['partial'], result['undo'], result['reconciliationRequired']),
          (False, 'nativeToggleUnconfirmed', True, None, None, None, None, True))

    def switched_profile(_target, _active):
        fx.organizer._profile = 'Second'
        return True

    with patch.object(ml, 'setActive', side_effect=switched_profile):
        result = svc.toggle(body)
    check('toggleSwitchedProfile',
          (result['applied'], result['profile'], result['profileStillCurrent'], result['active'],
           result['changed'], result['undo'], result['persisted']),
          (False, 'Claude', False, None, None, None, None))
    fx.organizer._profile = 'Claude'

    with patch.object(fx.organizer, '_save_modlist'):
        result = svc.toggle(body)
    check('togglePendingDiskWrite',
          (result['applied'], result['active'], result['persisted'], result['persistedActive'],
           fx.read_bytes('profiles', 'Claude', 'modlist.txt') == before),
          (True, False, False, True, True))
    with patch.object(ml, 'setActive') as setter:
        result = svc.toggle(body)
        check('toggleNoOp', (result['applied'], result['changed'], setter.call_count), (True, False, 0))
    ml._essential.add(name)
    with patch.object(ml, 'setActive') as setter:
        result = svc.toggle(body)
        check('toggleEssential', (result['applied'], result['reason'], result['active'],
                                  result['changed'], setter.call_count),
              (False, 'modNotToggleable', None, False, 0))
finally:
    fx.cleanup()


fx, svc = make()
try:
    original = fx.read_bytes('profiles', 'Claude', 'plugins.txt')
    body = {'set': {'Beta.esp': True}, 'apply': True,
            'expectedServerBootId': svc.ctx.boot_id, 'idempotencyKey': 'locked'}
    with patch(common.NAME + '.loadorder.os.replace', side_effect=PermissionError('held')):
        code, result = svc.ctx.operations.invoke('/plugins/state', body, svc.plugins_state)
        code2, retry = svc.ctx.operations.invoke('/plugins/state', body, svc.plugins_state)
    check('persistenceFailed', (code, result['applied'], result['operation']['state']),
          (500, False, 'failed'))
    check('partialDisclosed', (result['partial'], result['persisted'],
                              result['memoryApplied'], result['reconciliationRequired']),
          (True, False, True, True))
    check('originalIntact', fx.read_bytes('profiles', 'Claude', 'plugins.txt'), original)
    check('retrySameFailure', (code2, retry['operation']['id']), (500, result['operation']['id']))
    check('draftRemoved', [p for p in os.listdir(os.path.dirname(fx.plugins_txt()))
                           if p.startswith('.mo2aibridge-')], [])
    healed = svc.plugins_state({'set': {'Beta.esp': True}, 'apply': True})
    check('retryReconciles', (healed['changes'], healed['persisted'],
                             b'*Beta.esp' in fx.read_bytes('profiles', 'Claude', 'plugins.txt')),
          ([], True, True))
    backup_bytes = open(fx.plugins_txt() + '.bak', 'rb').read()
    converged = svc.plugins_state({'set': {'Beta.esp': True}, 'apply': True})
    check('backupPreserved', (converged['file']['unchanged'],
                             open(fx.plugins_txt() + '.bak', 'rb').read() == backup_bytes),
          (True, True))
    with open(fx.plugins_txt(), 'wb') as out:
        out.write(b'*Alpha.esp\r\n*Gamma.esl\r\n')
    missing = svc.plugins_state({'set': {'Beta.esp': True}, 'apply': True})
    check('missingNotSuccess', (missing['applied'], missing['failed'], missing['file']['notInFile']),
          (False, True, ['beta.esp']))
finally:
    fx.cleanup()

r.done()

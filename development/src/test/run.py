# -*- coding: utf-8 -*-
"""Run every check in turn.

Offline suites run without MO2: source hygiene, the busy logic, the strings, the update rules,
the contract of every route against a fake mobase, the transport on a real loopback
socket, mutation failure/retry contracts, patch regressions, HTTP limits and native archive
installation/accounting. Optional Qt suites also run without MO2. The other four need a running manager and are skipped when the bridge does not
answer: a skip is not a failure but an honest "there was nothing to check against".

The offline suites come first on purpose: they see the code lying on disk, while the
acceptance ones see the code MO2 loaded when it started. Until the manager is restarted
those are different versions.
"""
import os
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if '--offline' in sys.argv[1:]:
    # Never even probe the owner's manager when source-only verification is intended.
    os.environ['MO2AIBRIDGE_OFFLINE'] = '1'
sys.path.insert(0, HERE)
import common  # noqa: E402
SUITES = ['test_sources.py', 'test_packaged_build.py', 'test_busy_logic.py', 'test_i18n.py', 'test_policy.py',
          'test_contract_offline.py', 'test_inspection.py', 'test_transport_offline.py', 'test_mutation_failures.py',
          'test_patch234.py', 'test_native_adapter.py', 'test_install_accounting.py',
          'test_order_persistence.py', 'test_archive_listing.py', 'test_provenance.py',
          'test_installation_audit.py', 'test_master_examples.py', 'test_profile_preservation.py',
          'test_rar_archives.py', 'test_archive_resources.py', 'test_plugin_state_bytes.py',
          'test_launch_validation.py', 'test_update_targets.py', 'test_busy_state.py', 'test_download_activity.py',
          'test_mod_removal.py', 'test_modui.py',
          'test_profileui.py', 'test_modalui.py', 'test_launch_observation.py',
          'test_vfs_verify.py', 'test_research.py', 'test_research_ui.py', 'test_generators.py',
          'test_profile_compatibility.py', 'test_profile_compatibility_resources.py', 'test_protocol.py',
          'test_health_logging.py', 'test_lifecycle.py', 'test_http_limits.py',
          'test_operation_lifecycle.py', 'test_snapshot_contract.py',
          'test_bridge_identity.py', 'test_w4_dependency_step.py', 'test_w4_inverse_admission.py',
          'test_routes.py', 'test_plugins_txt.py', 'test_install_modes.py',
          'test_busy_live.py']
SKIPPED = 77

bad = skipped = 0
with tempfile.TemporaryDirectory(prefix='scratch-', dir=HERE) as scratch:
    env = dict(os.environ, TEMP=scratch, TMP=scratch, TMPDIR=scratch, PYTHONDONTWRITEBYTECODE='1')
    for name in SUITES:
        print()
        print('=' * 78)
        code = subprocess.call([sys.executable, '-B', os.path.join(HERE, name)], env=env)
        if code == SKIPPED:
            skipped += 1
        elif code:
            bad += 1

print()
print('=' * 78)
print(common.T('report.suites', total=len(SUITES), bad=bad, skipped=skipped))
sys.exit(1 if bad else 0)

# Bridge plugin activation readback regression evidence

Tags: mo2, verification

Evidence ID `bridge-activation-readback-offline-test`. Obligation `bridge-activation-readback-gate`.

Bridge `develop` at `bd2052e14b03ea7f66c4fe075171db1930dd8a86` was exported into a disposable directory. `python src/test/run.py --offline` with Python 3.12.9, PyQt 6.7.1, Qt 6.7.1 and offscreen rendering passed 35 suites, with four native suites skipped and no failures. The submission's `receipts/offline-source.log` has SHA-256 `de83c799f2bb35e103eb82dd807a0a5f528c1b5504aa84ff1f091b4bf7a655c9`.

`src/test/test_plugin_state_bytes.py` exercises incomplete readback, unknown initial inputs, setter faults before or after side effects, exact HTTP-operation-layer replay, and scope-bound undo. It compares full profile-file bytes and checks that early failures create no Bridge backup file. The fake organizer exposes deliberate failures deterministically and uses disposable real files. The three-valued effect policy and native-accounting boundary remain subject to isolated native MO2 qualification.

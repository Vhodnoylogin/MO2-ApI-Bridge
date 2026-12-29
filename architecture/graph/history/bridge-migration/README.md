# Legacy Bridge sources

The original plugin history is reachable from `86db74c`. The unmodified
[commit map](commit-map), [ref map](ref-map) and [first changed commits](first-changed-commits)
come from the old Bridge checkout's Git filter-repo metadata. The map covers
37 source commits. Five have no filtered successor. All 37 original commits
and the 32 nonzero successors remain available in the local history.

## Original revisions

The original commits are retained under `refs/archive/bridge-legacy/` in the
local Git database. They are independent of development branches. List them
with `git for-each-ref refs/archive` and inspect a revision with
`git show refs/archive/bridge-legacy/<suffix>`. These refs stay local.

| Local suffix | Original commit | What it preserves |
|---|---|---|
| `vfs-capacity-20261124` | `10c3b0bc66241749beb759c99cfa53bb977e7a20` | Detached VFS worktree. Its 256-path limit now applies through the shared batch validator. |
| `graph-source-20261202` | `d2490cbb158cd14bb489d2ecba667be68856b8b6` | `codex/agpk-graph-source-881bfb2b861eb7bbfd433947`. The later graph includes its 13 nodes and 20 edges. |
| `archive-ownership-20261102` | `774976cbe61d8966129c320a1c11285329a98320` | Earlier resource-ownership revision corresponding to `3b1998e`. |
| `health-logging-20261011` | `a6ffbc1835f3702806526535061bf76361ff3de4` | Earlier revision of the patch in `a0c76c1`. |
| `master-oracle-20261209` | `9cf4c02c8a7f85b174fd7b0b13c5ccdd13ddb583` | Original test against `939676c` in the isolated qualification checkout. |
| `supplement` | `fe66dd4e3d22f7d4d56bc15ff099d262330438e8` | Original working bytes, obsolete settings, intermediate diffs and finite-model inputs. Never installed. |

The old `main` and `work/agpk-w4-ready-20261209` pointed to `939676c` (v2.3.8).
The old `develop` pointed to `8f91b42`. The other copies included `d8a7b38`
and `b0201f6`. All seven working changes on the latter match `84ad387` after
line-ending conversion. The separate `refs/archive/bridge-239-claw-rc-20261215`
retains `cfb78c2`. The earlier Mod Sources checkout used `24c8726`.

## Formal sources

The [active master order sources](../../../verification/formal/active-master-order/)
come from `Builds/mo2-agpk-w4-939676c`. The referenced example at
`939676c4a6e6634b77dbc1ab62f6b46edee88dd1` has Git blob
`c69b6c5ef4fbddef7d39d95b8f27705e70135ec1`. The [offline tests](../../../../development/src/test/test_master_examples.py)
read the seven exact cases from `test-spec.json` and also enumerate 79,024
graphs of up to three plugins with one possible external master.

* `BridgeProjection.lean` checks the single-edge model. The historical receipt
  hashes `model.json` and `proofs.json` as compact, sorted-key UTF-8 JSON with
  literal Unicode. The source hash covers the file bytes. The projection has
  unused variables in its generated propositions and proofs.
* `ReadOnlyPluginGraph.lean` checks that the report is empty exactly when every
  active plugin has a known header and all its masters are active and earlier.
  The two general theorems use `propext` and `Quot.sound`. The seven concrete
  cases and the nine projection checks have no axiom dependencies.
* The [profile-write proposal](../../../verification/formal/profile-write-proposal/)
  comes from `Builds/bridge-239-steamvikings-20261209`. Its five small proofs
  concern prerequisite checks and reversal of saved markers. The JSON files
  record proposed decisions and examples at the time.

To check the sources from `architecture/verification/formal` with Lean 4.29.1, run

```text
lean active-master-order/BridgeProjection.lean
lean active-master-order/ReadOnlyPluginGraph.lean
lean profile-write-proposal/profile-write-model.lean
```

These are proofs about model inputs. MO2 collection, native writes, file
freshness and the Python implementation require separate checks. The shipped
plugin has no Lean dependency.

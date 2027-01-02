# MO2 API Bridge | Architecture and provenance

## Native development

[Native product structure and verification boundaries](native-design.ru.md) describes the C++ migration, optional Research, integration with Autotest and proposed Vortex work. The historical record below refers to the relocation snapshot.

## Product state at relocation

Source revision `84ce507b70ca0d35d552880da47472844a322a04` on develop, version 2.3.9 candidate.
The [route refactor and point query](graph/bridge-contracts-20261216.md) retained 36 bindings and added a read-only point query.
See the [current HTTP API](../development/src/main/plugin_mo2aibridge/API.md).
The [isolated MO2 audit](graph/product-evidence/bridge-live-1216.md) records dates, measurements and coverage limits.
The [engineering guide](../development/docs/engineering.md) describes runtime boundaries and installation hazards.

Decision 3373098153514000004 accepted the [six corrections](graph/functional/bridge-six-w4.md)
at Journal revision `23870db171ceb19ad36bfa955dfad30333759517` with acceptance recorded in
`cfcc1a4c9474f790c994655be64c56c0102fddcc`. Earlier proposals retain their original status text.
[Exact identity](graph/product-changes/bridge-identity-w4.json) was implemented in
`fa9bac9ef4be6ab5f2dcb90237655336ab8faf96`.
The [five remaining designs](graph/product-plans/bridge-successors-w4-review.md) cover Qt thread boundaries,
path ancestry, plugin stability, replacement testing and legacy HTTP coverage.
They reached model preflight only. The [historical stopping point](graph/product-evidence/bridge-successor-inputs-1216.json)
records the missing Qt input. No new host qualification or release follows from moving files.

## Related managers

[Vortex integration assessment](vortex-assessment.md) compares existing tools, deployment evidence, the Autotest prototype and possible distribution models.

## Reading the records

- [Bridge history and source maps](graph/history/bridge-migration/README.md) identify
  the legacy worktrees, archived commits and recovered Lean models.
- [Product snapshot](graph/graph-snapshot.json) and [identity fragment](graph/fragments/bridge-identity-w4.json)
  retain the original bytes from `docs/development/graph-snapshot.json` and `docs/development/graph/`.
  Links and source locations inside versioned evidence refer to those historical checkouts.
- [Requirements and dependencies](graph/requirements.json) link to contracts and observations.
  [Registration evidence](graph/product-evidence/bridge-registration-w4.json) includes the relationships to product features.
  The snapshot and fragment are separate records. Do not count the same identifiers twice.
- Historical material comes from `projects/skyrim-modding/knowledge/` at Journal
  `86429109a2cf0f90bdb57077c290d083ad23fb6b`. Paths below that prefix are relative to
  `graph/` for design and evidence, or `verification/` for formal sources, proof terms and solver inputs.
  Shared requirements, claims, December 2 pins and the cross-product plan are Bridge excerpts.
  Relative documentation links and the route check's test import were adapted.
  Old workflow commands, approvals and deployment instructions in archived records carry no current authority.
  Development, packaging and offline checks require no Journal or AGPK.
- For current files map `src/main/pack.py` to `development/tools/pack.py`, test guides to
  [testing](../development/docs/testing/README.md) and remaining `src/` paths to `development/src/`.
  The runtime licence and API guides stay inside the package for direct installation and ZIP distribution.

## Verification material

[Claims](verification/formal/claims.json) identify the SMT models.
The [Lean source](verification/formal/bridge-paths-20261216.lean) uses Lean 4.29.1.
[Model declarations](graph/product-architecture/) include the Lean version and assumptions.
Matching proof terms are in [verification/product-architecture](verification/product-architecture/).
[Candidate and negative SMT inputs](verification/functional/) accompany the contracts.
Recorded solver outcomes apply only to their stated models.

From a full checkout with the original Git history, compare all bindings on the fake host using

```text
python architecture/verification/formal/bridge-routing-20261216.py --verify
```

This reads the old sources at `b3cfd485b166885d299ca29ee748a603db37fd5d` via Git.
The current [offline suites](../development/docs/testing/README.md) also work without that history.

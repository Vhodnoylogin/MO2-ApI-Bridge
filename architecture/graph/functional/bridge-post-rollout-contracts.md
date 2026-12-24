# MO2 ApI Bridge guarded operations

Tags: mo2, architecture, verification

This submission proposes graph entries for two existing behaviors. The owner instructed the Bridge to report the absence of confirmed process creation, and later asked that the English user description supply the starting specification for source and test checks. A2, A5 and A7 of that audit govern these entries. The desired behavior is the premise for checking conformance. The specific predicates below are proposed for review. They have no separate Git approval revision yet.

## bridge-launch-unconfirmed

An admitted tracked `POST /run` whose MO2 call returns no usable launch process handle must provide a terminal refusal with `reason: nativeStartUnconfirmed`, `started: false`, `applied: false` and no claimed process or game outcome. `GET /operations?id=…` exposes its terminal receipt, and repeating the same body, key and boot returns the retained result. The caller continues to own launch, recovery and game-result decisions.

### bridge-launch-unconfirmed-contract

This scope requires a valid tracked request, matched requested guards, a live compatible host and retained boot-scoped operation state. A usable borrowed handle with a positive PID and a failed duplicate is a different case. It can confirm dispatch while identity, ownership and exit remain unresolved. HTTP 200 transports both confirmed and refused outcomes. The top-level fields and operation state carry the decision. A successful native or main-thread job can still produce the refused response.

### bridge-launch-unconfirmed-replay

In the exact published archive on portable MO2 2.5.2, use a native cancel fixture with a sentinel binary that does not exist. Observe an HTTP 200 terminal `refused` operation with `nativeStartUnconfirmed`, no PID, process, loader or game evidence, and an unknown game result. Poll by operation ID, repeat the identical tracked body in the same boot, compare the operation and terminal payload, and count a single native veto. Keep a positive benign VFS-helper control and its distinct tool exit separately.

## bridge-activation-readback

For a validated nonempty `POST /plugins/state` apply request, the Bridge may initiate its `plugins.txt` write only when no requested setter threw and every requested activation was observed to match in the pinned profile. Missing or unavailable state is unknown. A profile departure observed across the native calls invalidates the after-state samples. A refusal before the write must describe observed changes and needed reconciliation.

### bridge-activation-readback-contract

The initial name/state validation, guard checks and existing byte-preserving marker writer apply as before. The evidence domain is the requested names in one compatible live host. `partial` and `memoryApplied` are true when an activation change is observed, false when all requested states were verified unchanged, and null if there is uncertainty with no observed change. Requested-state undo can include only independently verified changed names. The failure undo binds to the verified profile and instance. Mutations triggered in unrelated rows, interleavings that escape samples, external writes and atomicity across MO2 and disk are outside the evidence.

### bridge-activation-readback-gate

Show that the modeled gate requires the original profile, known matching samples and no setter exception. Show that its effect and reconciliation rules preserve unknown and distinguish confirmed changes. Verify satisfiable assumptions and expose witnesses for dropping the setter check, accepting unknowns as matching and flattening unknowns to unchanged. Separately exercise earlier setter effects, readback failures, profile departure, guarded undo and exact failure replay through the pinned source with disposable files. The model and fake-host tests are complementary. Qualification on the exact candidate inside native MO2 remains open.

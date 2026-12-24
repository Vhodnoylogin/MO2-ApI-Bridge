# Bridge prospective corrections on develop

Owner approval in 01a27f8e-2c9b-7bd0-b1a9-243160216f1e of all six items from the [audit](../product-evidence/bridge-live-1216.md) at 6f0bf57d00122b698f526138a02f5d971739a3dc. Decision 3373098153514000004 pending registration. No release or change of shared authority.

A flag is affirmative only at integer one. Every model is a projection of the stated rule. Each negative control drops the middle input. Source binding, independent observations of inputs and the live checks remain separate.

## 1. bridge-selected-identity

Allow origin reads only after successful native lookup, exact canonical string equality and readable native identity. Reject aliases with 400 before calling getFileOrigins. Do not case-fold or silently trim.

Inputs in order: found exact readable. One means the criterion holds. Zero is the counterexample value. The output is a decision to allow native collection (1), accept boundary evidence (2 to 4) or pass the test (5 and 6), with one for allow and zero for deny.

Acceptance checks: alpha resolving Alpha, missing target, unavailable name, exact Unicode, unknown and empty origins, duplicates and target guards.

## 2. bridge-qt-boundary

Accept a sample only when native calls ran on Qt, filesystem work ran off Qt and only immutable value data crossed the boundary. Preserve legacy normalized paths.

Inputs in order: native worker isolated. One means the criterion holds. Zero is the counterexample value. The output is a decision to allow native collection (1), accept boundary evidence (2 to 4) or pass the test (5 and 6), with one for allow and zero for deny.

Acceptance checks: instrument thread IDs for realpath, lstat and native calls on both boundaries, simulate a slow disk and measure window latency.

## 3. bridge-path-ancestry

Permit a definitive disk verdict only under an absolute trusted mod root with verified unredirected ancestors and a safe descendant walk. Missing under a known parent is false. Unreadable or redirected ancestry is unknown.

Inputs in order: root ancestors descendants. One means the criterion holds. Zero is the counterexample value. The output is a decision to allow native collection (1), accept boundary evidence (2 to 4) or pass the test (5 and 6), with one for allow and zero for deny.

Acceptance checks: root, parent junction, nested link, ordinary file as parent, denied access, absent leaf, volume root, UNC uncertainty and reparse attributes. No hostile concurrent replacement guarantee.

## 4. bridge-plugin-stability

Keep rows only if profile, mod identity and order agree, native plugin state and priority agree, and the Bridge mutation epoch is unchanged and idle. Unavailable boundary invalidates the batch.

Inputs in order: order plugins epoch. One means the criterion holds. Zero is the counterexample value. The output is a decision to allow native collection (1), accept boundary evidence (2 to 4) or pass the test (5 and 6), with one for allow and zero for deny.

Acceptance checks: toggle plugin only, reorder only, archive conflict and active winner, profile swap, simultaneous Bridge operation and unchanged control. Compare native resolve and origins. No external ABA guarantee.

## 5. bridge-replace-oracle

Pass the replacement test only with an unchanged refused preimage without the key, exact confirmed replacement including metadata and recycle evidence, and verified cleanup. Use only a disposable owned mod.

Inputs in order: refusal confirmed cleanup. One means the criterion holds. Zero is the counterexample value. The output is a decision to allow native collection (1), accept boundary evidence (2 to 4) or pass the test (5 and 6), with one for allow and zero for deny.

Acceptance checks: omit confirmation, authorize a synthetic archive, check prior file removal, retained metadata, cleanup and unchanged unrelated files.

## 6. bridge-legacy-http

Require all 36 original method and handler bindings, original authentication and replay classes, and matching prior request and response behavior. Keep the added endpoint a fresh read.

Inputs in order: mapping guards behavior. One means the criterion holds. Zero is the counterexample value. The output is a decision to allow native collection (1), accept boundary evidence (2 to 4) or pass the test (5 and 6), with one for allow and zero for deny.

Acceptance checks: compare frozen routing oracle, missing authentication, positive and negative fixtures, replay and mutation exclusion, native reads and offline launch and Nexus controls. Do not infer live coverage for skipped cases.

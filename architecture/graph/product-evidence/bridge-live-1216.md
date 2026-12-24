# Bridge W4 retrospective audit and owner decision request

16 December 2026. Assignment @journal/bridge-live-1216, journal 9d2b3bd6d724510d3b8681d9bb2146bcdf045928. Reviewed develop. No source changes, promotion or release. Decision requested below. [Machine observations, SHA-256 manifest, Lean and Z3 inputs](bridge-live-1216.json).

## Chronology and admission

| Local time UTC+3 | Evidence | W4 disposition |
|---|---|---|
| 15 December | cf4620f825c30126dbc0a1388b993b3a4e91beae | Old comparison tree. Historical native qualification does not qualify the new tree. |
| 19:17:16 | abf95d0d1d8942892b73b122970f2c3da9a2243e | Inventory and locale refactor already implemented. No prior W4 plan found. |
| 19:32–19:33 | [Existing model checks](../bridge-contracts-20261216.md) at d9229e406c0c71770485678e5386446dd4bcd2e6 and c39b8c7baaa500cdfe3af1ce7011669aa8f5f925, formal receipt 20261216T163334Z-007c8f40793343b8a225f57394404dce | Preliminary to dispatch and paths only. Lean and Z3 checked abstract policy, projection, stability and priority. No proof of the executable, exact name or absence of Qt disk access. Local proposed classifier was rejected even though the critic passed it. |
| 19:34:38 and 19:38:19 | 2cc8cee1fe210880ce1e0eae48b69a194dc814a9 then 8a909daf01884a16ce03611bb12514f2a4018b9c | Dispatch followed by POST /analyze/paths. Offline cases, route oracle, seven mutation failures and tenets of the earlier contract are supporting evidence. No W4 test topology or approved worker replacement. |
| 19:44:23 | b2438721cf1c5f1ba99324c2f017e7240a1b1de9 | Snapshot and assignment saved. Same src as 8a909da. Tested revision. |
| 19:46:47 | 49144b4cbf9bf0845c663e53ce767870358fe88d | Confirmed shared registration unchanged. Later than both changes. Contains Bridge launch and activation material, incomplete-process scan check and historical evidence. No selected path or routing obligation. Later manifest also has unrelated additions. |
| After implementation | This audit, independent source and evidence review, exact Git source staging and isolated MO2 checks | Observations only. product-development start identified workflow 4 and registeredAtHead false. No accepted Bridge-specific design for this scope, admissible v4 plan, prior test proofs, exact local developer and critic acceptance, graph-generated implementation, managed mutation and acceptance receipts, bound primary review or finish. |

Prior checkpoints verify provenance. They cannot supply a missing parent-bound plan. Do not claim retroactive conformance or rewrite history. New work requires owner-scoped requirements and decisions, Lean architecture judgments, satisfiable positive witness, rejected weak model, verified per-obligation tests and a managed plan receipt on the exact clean parent. Then local developer and critic, exact accepted bytes, source graph and commit, managed tests with controlled defects, acceptance after tests, independent primary review via request-review and complete-review, finish and local save. No publication authorized.

## Live method

Ten launches of a separate portable MO2 2.5.2, all exit 0, via shared Polygon reservation and clearance. No game or working manager started. Used copies of Skyrim SE executable and five masters, MO2 from TEST SE without Root Builder, private profiles, downloads and mods. Offline manager settings, loopback port 18962, token and PID/profile-root checks. Runtime files staged from Git blobs, no packaged fingerprint, session build hash null. Retained exact file digests. No edits to installed profiles. First pilot clearance needed UTF-8 quote repair after normal exit. Private test files remain separate. A preliminary queue status used a nested path, corrected before any reservation. The authoritative queue was Local/skyrim-polygon/queue.sqlite3.

Installed SkyUI and UIExtensions ESP/BSA files plus deterministic loose Alpha, Beta and Gamma fixtures. Profile TestA places inactive Gamma above Beta above Alpha. TestB enables Gamma above Alpha above Beta. The comparison used TestA and matched all 3139 non-meta file hashes, mod lists, four resolutions and projected inventory fields. Alpha contained 3131 files. Old / new / new / old sessions, per-session warmup then 21 serial timed calls per case including HTTP startup and JSON decoding. Same machine, warm caches, fixed within-session order and only two sessions per version. Percentiles use nearest rank. Background load uncontrolled.

| Work | Median ms | p95 ms | Window p95 / max ms |
|---|---:|---:|---:|
| Old GET /analyze?name=Alpha&limit=10 | 29.82 | 48.22 | 18.22 / 24.88 |
| New same call | 24.84 | 36.20 | 9.07 / 11.39 |
| Old four-row projection | 61.37 | 94.89 | 4.83 / 23.60 |
| New same five calls | 49.41 | 76.17 | 1.89 / 5.69 |
| New POST four paths | 13.71 | 27.16 | 0.43 / 0.89 |
| New POST 128 deep paths, 22 timings | 24.87 | 46.23 | 0.34 / 1.45 |

For four stable regular or missing paths, GET /analyze?name=Alpha&limit=5000&conflicts=0 returned the entire inventory. Normalize separators, test membership and call /origins per path. Compare path, status, looseMember, origins, provider and winner in order. Exact equality on both versions and new POST. Multi-call sampling cannot reproduce snapshot, error semantics or duplicate concurrency guarantees. No claim that five calls are optimal for every client. UI probe used WM_NULL with SendMessageTimeoutW to the MO2 main window, sleeping 2 ms between probes, no timeouts. Idle window p95 0.32 and 0.16 ms. This measures sampled message latency with minimized startup, not rendering or input to display latency.

## Results and independent review

- 36 unchanged keys, targets and replay policies. All unauthenticated probes returned 403. Authenticated empty-input GET and POST probes (private export destination) matched by status, top-level keys and reason. This includes refusals, without successful external Nexus, program launch or window control coverage. 35 offline suites passed again, four skipped. On each live revision 24 route and nine plugin-state assertions passed. Installation suite passed 16 and failed four on each. The test omits the required replace key. Separate isolated replacement refused without confirmation, preserved original, succeeded with confirmation and removed only the fixture on both. First focused harness expected automatic Data stripping in copy mode, corrected the observation path and removed the retained fixture. No edited product tests.
- Alpha conflict reported Beta then Alpha. After Gamma activation /origins returned Gamma, Alpha, Beta. TestB gave Gamma, Beta, Alpha. Winners agreed with /resolve and focused reads of actual marker bytes. Preserve native tail order without assuming sorted losers. Disabled Gamma has physical membership without provider status. SkyUI ESP reported SkyUI. A missing file returned false and empty origins. Traversing through a regular file yielded unknown membership and incomplete batch. Duplicate slash variants retained order. Invalid paths, over-limit, absent name and mismatched profile refused.
- Two TestA to TestB races invalidated all 128 rows. Four further overlapping activation requests gave three snapshot-diverged and one bridge-mutation-active with all four evidence fields null. Two earlier reads completed with ok before the writer returned. HTTP overlap alone cannot prove a mutation between samples. TestA was restored.
- Independent agent /root/bridge_review reviewed cf4620f..b243872 and the four raw timing runs, verdict changes required. Confirmed name bug twice. Input alpha resolves Alpha, origins [Alpha], winner Alpha and provider false. reading.py 141–158 and 455–472 also use realpath inside Qt. vfsverify.py 65–96 checks root and descendants, leaving redirected ancestors and time-of-check races outside that proof. Plugin-only order changes are not covered by mod order checks. No claim of archive winner stability, external ABA detection or transactional reads. The independent agent confirmed comparable data and the latency limitations. This review lacks the managed W4 binding.

## Owner proposal, pending

Approve a prospective correction on develop only. Enforce the documented exact installed name on POST /analyze/paths by rejecting noncanonical aliases with HTTP 400 before origin reads. Preserve canonical names, unknown versus empty and native order. Keep existing 36 contracts, require filesystem canonicalization outside Qt, document the trusted root and single-sample boundary, reject uncertain redirects, and separately qualify archive and plugin drift. Correct the install test oracle to exercise refusal and confirmed replacement. No released artifact or change to shared registration.

Candidate requirement bridge-selected-identity, observable bridge-selected-identity-contract, obligation bridge-selected-identity-check. The evidence JSON embeds a Lean model of exact lookup and Z3 positive, equivalence and negative cases. Both passed retrospectively for the proposal only. Code remains unchanged. The checks assume a trustworthy canonical name and truthful ordered origins. The owner and coordinator must reconcile the missing entries with project authority before managed admission. This is neither a signed baseline nor a plan receipt.

Raw files and reproduction scripts are stored locally in Local/chats/mo2-api-bridge/bridge-live-1216-1c126d561a984a47b3e012dc698ffa9f. Use only a fresh isolated workspace, a verified idle shared queue and a fresh authorization for any future run. Do not replay prior clearance or ownership records.

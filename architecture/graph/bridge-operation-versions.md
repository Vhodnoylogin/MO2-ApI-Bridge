# Bridge launch relationships

A graph edge identifies a historical interface used by a consumer. It does not select a machine installation.
Store the compatible range, the observed build, and the immutable source revision as separate facts.
An open lower bound such as 2.3.7+ is a candidate range, pending evidence for that interface.
Do not infer a minimum or an upper bound from a single observation.

| Consumer | Historical reference | Interpretation |
|---|---|---|
| CLAW test environment | mo2-api-bridge-session-launch-v237 | Contract at 10e52bc. No evidence for a CLAW-specific install. |
| Autotest owned startup | mo2-api-bridge-session-launch-v237 and v238 | The imported journal represents v238. Both original references are retained in the local migration inputs. |

The legacy CLAW dependency graph and the two Autotest uses in the pre-import links are source history.
The Nov 20 candidate 4822d6e is distinct from the referenced 2.3.7 release.
Archived project evidence includes bridge-238-scan-and-roles.md and autotest-91d0d17-se-vr-live-followup-20261204.md.
The latter covers TEST VR. During migration the 56 files in the 2.3.8 reference package matched all four installations.
Reference archive SHA-256 is a9180a03289dcf4f9b666521d19319f3c8f0656b257c2871c68e075db2651504.
A file match establishes neither the running instance nor adoption of Bridge 2.3.9.

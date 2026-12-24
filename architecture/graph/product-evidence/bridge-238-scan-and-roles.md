# MO2 ApI Bridge 2.3.8 process-scan and installation evidence

Tags: development, evidence, skyrim

GitHub `main` and the peeled release tag were confirmed at `939676c4a6e6634b77dbc1ab62f6b46edee88dd1` on 2026-12-03.
The public archive has SHA-256 `a9180a03289dcf4f9b666521d19319f3c8f0656b257c2871c68e075db2651504`.
[GitHub release](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/tag/v2.3.8).

The isolated MO2 2.5.2 process-snapshot fault returned HTTP 200 with `busyKnown: false`
from authenticated `/ping`. Its `/toggle` call refused with `reason: busy`, leaving the
profile bytes unchanged. A later complete scan allowed the scoped activation, then
the test restored the original profile exactly. Independent installation readback
matched 56 members and the authenticated runtime fingerprint in each of TEST SE,
TEST VR, Gaming SE and Gaming VR. Profile bytes rewritten by native MO2 were restored.
The extracted package and source also passed offline tests. Full SKSE launch and
profile VFS/plugin-order convergence require separate evidence.

CLAW setup and Autotest's owned startup currently have older graph pins. Review their
exact caller fixtures and retest each required behavior before changing those pins.

## Retained inputs

- `Builds/bridge-238-rc5-20261202/native-process-guard/attempt-01/receipts/result.json` · SHA-256 `be023fea8bd64cdddd904445acee5fe1f71026dfbc2ffad44e4d596ad7f245c1`.
- `Builds/bridge-238-rc5-20261202/four-role-deployment/independent-review.json` · SHA-256 `1bcc51acc8785f33bfcfc9a997b98a076e46b94fa4ead8726c1efe3ce2d1fcb5`.
- `Builds/bridge-238-rc5-20261202/qualification/github-publication.json` · SHA-256 `a7e4a8586f185ebc6add9c39220d2dcc1fc1aa4b6753429b6d733307ec4a090a`.
- `Builds/bridge-238-rc5-20261202/qualification/offline-source.log` · SHA-256 `dce6360f835c8c0c2de414ec0901d297adf08609568538d4ca8ec959706c61e3`.
- `Builds/bridge-238-rc5-20261202/native-process-guard/attempt-01/receipts/http-02.json` · SHA-256 `21f34229e32b18259c9a3444ffae79b1a779504cc0031955986a86c62540fa99`.

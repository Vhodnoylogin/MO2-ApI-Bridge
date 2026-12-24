# Incomplete process scan fails closed

Tags: development, evidence, skyrim

For a started Bridge with the pinned game executable and an incomplete Windows process scan, GET /ping returns HTTP 200 with busyKnown false. A scoped write attempt during that fault is refused with reason busy and preserves the profile. Following a fresh complete scan, the same valid write can proceed on the disposable fixture, then restoration recovers the original profile bytes.

Trace to existing requirement `bridge-launch-unconfirmed` through contract `bridge-incomplete-process-scan-v238-contract` and obligation `bridge-incomplete-process-scan-v238-check`. The scope describes an observable acceptance check.

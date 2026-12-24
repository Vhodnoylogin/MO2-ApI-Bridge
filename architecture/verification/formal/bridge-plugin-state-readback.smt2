; Apply with a validated, nonempty set of native plugin names.
; Count only confirmed observations from the pinned profile.
(declare-const profileCurrent Bool)
(declare-const setterRaised Bool)
(declare-const requested Int)
(declare-const unknown Int)
(declare-const mismatches Int)
(declare-const observedChanges Int)
(assert (> requested 0))
(assert (and (>= unknown 0) (<= unknown requested)))
(assert (and (>= mismatches 0) (<= mismatches (- requested unknown))))
(assert (and (>= observedChanges 0) (<= observedChanges (- requested unknown))))
(assert (=> (not profileCurrent) (= unknown requested)))

; A successful native readback is a prerequisite for writing, including on retry.
(declare-const permitWrite Bool)
(assert (= permitWrite (and (not setterRaised) (= unknown 0) (= mismatches 0))))
; Effect result: 1 for observed change, 0 for unchanged, -1 for unobserved.
(declare-const effect Int)
(assert (= effect (ite (> observedChanges 0) 1 (ite (> unknown 0) (- 1) 0))))
(declare-const reconciliation Bool)
(assert (= reconciliation (or (> unknown 0) (> observedChanges 0))))
(assert
  (and
    (= permitWrite (and profileCurrent (not setterRaised) (= unknown 0) (= mismatches 0)))
    (= (= effect (- 1)) (and (> unknown 0) (= observedChanges 0)))
    (= (= effect 1) (> observedChanges 0))
    (= reconciliation (not (= effect 0)))))

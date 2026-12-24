; A fixed sampled dependency A requires M. Encode broken-edge sets as indicators.
(declare-const a0 Bool)
(declare-const m0 Bool)
(declare-const a1 Bool)
(declare-const m1 Bool)
(declare-const diskA0 Bool)
(declare-const diskM0 Bool)
(declare-const diskA1 Bool)
(declare-const diskM1 Bool)
(declare-const complete Bool)
(declare-const forward Bool)
(declare-const inverse Bool)
(assert (= forward (and complete
  (=> (and a1 (not m1)) (and a0 (not m0)))
  (=> (and diskA1 (not diskM1)) (and diskA0 (not diskM0))))))
(assert (= inverse (and forward
  (=> (and a0 (not m0)) (and a1 (not m1)))
  (=> (and diskA0 (not diskM0)) (and diskA1 (not diskM1))))))
(assert (and
  (=> (and a1 (not m1) (or (not a0) m0)) (not forward))
  (=> (and a0 (not m0) m1) (not inverse))
  (= inverse (and complete
    (= (and a0 (not m0)) (and a1 (not m1)))
    (= (and diskA0 (not diskM0)) (and diskA1 (not diskM1)))))))

set_option maxHeartbeats 100000
def agpkClaim0 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : Prop := (
  (ite (depActive = 0) 0 (ite (depHeader = 0) 4 (ite (edgeCount = 0) 0 (ite (masterPresent = 0) 1 (ite (masterActive = 0) 2 (ite (masterOrder < depOrder) 0 3)))))) = observed
)

def agpkClaim1 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : Prop := (
  (ite (depActive = 0) 0 (ite (depHeader = 0) 4 (ite (edgeCount = 0) 0 (ite (masterPresent = 0) 1 (ite (masterActive = 0) 2 (ite (masterOrder < depOrder) 0 3)))))) = observed
)

def agpkClaim2 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : Prop := (
  observed = (ite (depActive = 0) 0 (ite (depHeader = 0) 4 (ite (edgeCount = 0) 0 (ite (masterPresent = 0) 1 (ite (masterActive = 0) 2 (ite (masterOrder < depOrder) 0 3))))))
)

def agpkClaim3 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : Prop := (
  observed = (ite (depActive = 0) 0 (ite (depHeader = 0) 4 (ite (edgeCount = 0) 0 (ite (masterPresent = 0) 1 (ite (masterActive = 0) 2 (ite (masterOrder < depOrder) 0 3))))))
)

theorem agpkCheck0 : (
  (agpkClaim0 (1 : Int) (1 : Int) (1 : Int) (1 : Int) (1 : Int) (0 : Int) (1 : Int) (0 : Int))
) := (
rfl
)
#print axioms agpkCheck0

theorem agpkCheck1 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : (
  (agpkClaim0 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) → (agpkClaim2 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed)
) := (
fun witness => Eq.symm witness
)
#print axioms agpkCheck1

theorem agpkCheck2 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : (
  (agpkClaim2 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) → (agpkClaim1 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed)
) := (
fun witness => Eq.symm witness
)
#print axioms agpkCheck2

theorem agpkCheck3 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : (
  (agpkClaim1 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) → (agpkClaim3 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed)
) := (
fun witness => Eq.symm witness
)
#print axioms agpkCheck3

def agpkDomain2 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) : Prop := ((depActive = 0 ∨ depActive = 1) ∧ (masterPresent = 0 ∨ masterPresent = 1) ∧ (masterActive = 0 ∨ masterActive = 1) ∧ (depHeader = 0 ∨ depHeader = 1) ∧ (edgeCount = 0 ∨ edgeCount = 1) ∧ (depActive = 1 → depOrder ≥ 0) ∧ (masterActive = 1 → masterPresent = 1 ∧ masterOrder ≥ 0 ∧ depOrder ≠ masterOrder) ∧ (masterPresent = 0 → masterActive = 0 ∧ masterOrder = -1) ∧ (depHeader = 0 → edgeCount = 0))

def agpkClass2_0 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) : Prop := (True)

theorem agpkCheck4 : (
  (agpkDomain2 (1 : Int) (1 : Int) (1 : Int) (1 : Int) (1 : Int) (0 : Int) (1 : Int)) ∧ (agpkClass2_0 (1 : Int) (1 : Int) (1 : Int) (1 : Int) (1 : Int) (0 : Int) (1 : Int))
) := (
⟨ ⟨ Or.inr rfl , Or.inr rfl , Or.inr rfl , Or.inr rfl , Or.inr rfl , fun active => of_decide_eq_true rfl , fun active => ⟨ rfl , of_decide_eq_true rfl , fun wrong => Nat.noConfusion ( Int.ofNat.inj wrong ) ⟩ , fun absent => Nat.noConfusion ( Int.ofNat.inj absent ) , fun missing => Nat.noConfusion ( Int.ofNat.inj missing ) ⟩ , True.intro ⟩
)
#print axioms agpkCheck4

theorem agpkCheck5 : (
  ∀ (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int), (agpkDomain2 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent) → (agpkClass2_0 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent) → (∃ (observed : Int), (agpkClaim0 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) ∧ (agpkClaim3 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) ∧ (observed = (ite (depActive = 0) 0 (ite (depHeader = 0) 4 (ite (edgeCount = 0) 0 (ite (masterPresent = 0) 1 (ite (masterActive = 0) 2 (ite (masterOrder < depOrder) 0 3))))))))
) := (
fun depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent admitted chosen => ⟨ ite ( Eq depActive 0 ) 0 ( ite ( Eq depHeader 0 ) 4 ( ite ( Eq edgeCount 0 ) 0 ( ite ( Eq masterPresent 0 ) 1 ( ite ( Eq masterActive 0 ) 2 ( ite ( LT.lt masterOrder depOrder ) 0 3 ) ) ) ) ) , rfl , rfl , rfl ⟩
)
#print axioms agpkCheck5

theorem agpkCheck6 : (
  ∀ (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int), (agpkDomain2 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent) → ((agpkClass2_0 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent))
) := (
fun depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent admitted => True.intro
)
#print axioms agpkCheck6

theorem agpkCheck7 : (
  (agpkDomain2 (1 : Int) (1 : Int) (1 : Int) (1 : Int) (1 : Int) (0 : Int) (1 : Int)) ∧ (agpkClass2_0 (1 : Int) (1 : Int) (1 : Int) (1 : Int) (1 : Int) (0 : Int) (1 : Int)) ∧ (¬ (agpkClaim3 (1 : Int) (1 : Int) (1 : Int) (1 : Int) (1 : Int) (0 : Int) (1 : Int) (1 : Int)))
) := (
⟨ ⟨ Or.inr rfl , Or.inr rfl , Or.inr rfl , Or.inr rfl , Or.inr rfl , fun active => of_decide_eq_true rfl , fun active => ⟨ rfl , of_decide_eq_true rfl , fun wrong => Nat.noConfusion ( Int.ofNat.inj wrong ) ⟩ , fun absent => Nat.noConfusion ( Int.ofNat.inj absent ) , fun missing => Nat.noConfusion ( Int.ofNat.inj missing ) ⟩ , True.intro , fun wrong => Nat.noConfusion ( Int.ofNat.inj wrong ) ⟩
)
#print axioms agpkCheck7

theorem agpkCheck8 (depActive : Int) (depHeader : Int) (depOrder : Int) (edgeCount : Int) (masterActive : Int) (masterOrder : Int) (masterPresent : Int) (observed : Int) : (
  (agpkClaim0 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) → (agpkClaim3 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed)
) := (
by
  intro agpkpremise0
  have agpkderived0 : (agpkClaim2 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) := agpkCheck1 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed agpkpremise0
  have agpkderived1 : (agpkClaim1 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) := agpkCheck2 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed agpkderived0
  have agpkderived2 : (agpkClaim3 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed) := agpkCheck3 depActive depHeader depOrder edgeCount masterActive masterOrder masterPresent observed agpkderived1
  exact agpkderived2
)
#print axioms agpkCheck8

namespace Bridge
-- An old route is either fresh, a GET or an operation. No old path equals the extension.
def invoke (post fresh : Bool) := post && !fresh
theorem policy : ∀ post fresh : Bool, invoke post fresh = true ↔
    post = true ∧ fresh = false := by decide

-- The result of a point lookup is projected back onto the original request,
-- not onto the de-duplicated work list.
theorem project {A B : Type} (f : A → B) (paths : List A) :
    (paths.map f).length = paths.length ∧
    ∀ n : Nat, (paths.map f)[n]? = (paths[n]?).map f := by
  constructor
  · simp
  · intro n
    simp

-- Complete batches require stable identity, an idle unchanged epoch and two
-- successful observations for every requested row.
def complete (stable idle : Bool) (rows : List (Bool × Bool)) :=
  stable && idle && rows.all (fun r => r.1 && r.2)
theorem sound (stable idle : Bool) (rows : List (Bool × Bool))
    (h : complete stable idle rows = true) :
    stable = true ∧ idle = true ∧ ∀ r ∈ rows, r.1 = true ∧ r.2 = true := by
  simpa [complete, and_assoc, List.all_eq_true] using h

-- Native priority is independent of physical loose membership.
theorem contested {A : Type} (winner other : A) (rest : List A) (h : other ≠ winner) :
    other ∈ (winner :: other :: rest) ∧ (winner :: other :: rest).head? ≠ some other := by
  simp [Ne.symm h]
end Bridge

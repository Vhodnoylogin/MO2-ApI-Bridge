import Std

/- The graph is a static input of ordered, already normalized identities, independent
   MAST sequences and native active load-order positions. Collection and freshness
   are outside this model. -/
namespace Mo2Graph

structure Plugin where
  name : String
  enabled : Bool
  order : Int
deriving Repr, DecidableEq

abbrev Headers := List (String × List String)

inductive Reason where
  | missingFileHeader
  | missingMaster
  | inactiveMaster
  | lateMaster
deriving Repr, DecidableEq

structure Issue where
  plugin : String
  master : Option String
  reason : Reason
deriving Repr, DecidableEq

def findRow (rows : List Plugin) (name : String) : Option Plugin :=
  rows.find? fun row => row.name == name

def findHeader (headers : Headers) (name : String) : Option (List String) :=
  (headers.find? fun row => row.1 == name).map Prod.snd

def edgeIssue (rows : List Plugin) (dependent : Plugin) (name : String) : Option Issue :=
  match findRow rows name with
  | none => some ⟨dependent.name, some name, .missingMaster⟩
  | some row =>
    if !row.enabled then some ⟨dependent.name, some name, .inactiveMaster⟩
    else if row.order < dependent.order then none
    else some ⟨dependent.name, some name, .lateMaster⟩

def pluginIssues (rows : List Plugin) (headers : Headers) (row : Plugin) : List Issue :=
  if row.enabled then
    match findHeader headers row.name with
    | none => [⟨row.name, none, .missingFileHeader⟩]
    | some masters => masters.filterMap (edgeIssue rows row)
  else []

def report (rows : List Plugin) (headers : Headers) : List Issue :=
  rows.flatMap (pluginIssues rows headers)

def Prior (rows : List Plugin) (dependent : Plugin) (name : String) : Prop :=
  ∃ master, findRow rows name = some master ∧ master.enabled = true ∧ master.order < dependent.order

def Valid (rows : List Plugin) (headers : Headers) : Prop :=
  ∀ row ∈ rows, row.enabled = true →
    ∃ masters, findHeader headers row.name = some masters ∧
      ∀ name ∈ masters, Prior rows row name

theorem edgeIssue_empty_iff (rows : List Plugin) (dependent : Plugin) (name : String) :
    edgeIssue rows dependent name = none ↔ Prior rows dependent name := by
  cases found : findRow rows name with
  | none => simp [edgeIssue, Prior, found]
  | some row =>
    cases enabled : row.enabled <;> simp [edgeIssue, Prior, found, enabled]

theorem report_empty_iff (rows : List Plugin) (headers : Headers) :
    report rows headers = [] ↔ Valid rows headers := by
  rw [report, List.flatMap_eq_nil_iff]
  constructor
  · intro checked row member enabled
    have clean := checked row member
    cases header : findHeader headers row.name with
    | none => simp [pluginIssues, enabled, header] at clean
    | some masters =>
      refine ⟨masters, ?_, ?_⟩
      · rfl
      · simp only [pluginIssues, enabled, if_true, header, List.filterMap_eq_nil_iff] at clean
        exact fun name listed => (edgeIssue_empty_iff rows row name).mp (clean name listed)
  · intro valid row member
    cases enabled : row.enabled with
    | false => simp [pluginIssues, enabled]
    | true =>
      obtain ⟨masters, header, prior⟩ := valid row member enabled
      simp only [pluginIssues, enabled, if_true, header, List.filterMap_eq_nil_iff]
      exact fun name listed => (edgeIssue_empty_iff rows row name).mpr (prior name listed)

def dep (active : Bool) (order : Int) : Plugin := ⟨"dep.esp", active, order⟩
def master (active : Bool) (order : Int) : Plugin := ⟨"master.esm", active, order⟩
def withEdge : Headers := [("dep.esp", ["master.esm"]), ("master.esm", [])]

theorem orderedMaster : report [dep true 1, master true 0] withEdge = [] := rfl

theorem absentMaster :
    report [dep true 1] [("dep.esp", ["master.esm"])] =
      [⟨"dep.esp", some "master.esm", .missingMaster⟩] := rfl

theorem inactiveMaster :
    report [dep true 1, master false (-1)] withEdge =
      [⟨"dep.esp", some "master.esm", .inactiveMaster⟩] := rfl

theorem lateMaster :
    report [dep true 0, master true 1] withEdge =
      [⟨"dep.esp", some "master.esm", .lateMaster⟩] := rfl

theorem unknownHeader :
    report [dep true 1, master true 0] [("master.esm", [])] =
      [⟨"dep.esp", none, .missingFileHeader⟩] := rfl

theorem inactiveDependent : report [dep false (-1), master false (-1)] withEdge = [] := rfl

theorem noDeclaredEdge :
    report [dep true 1, master true 0] [("dep.esp", []), ("master.esm", [])] = [] := rfl

#print axioms edgeIssue_empty_iff
#print axioms report_empty_iff
#print axioms orderedMaster
#print axioms absentMaster
#print axioms inactiveMaster
#print axioms lateMaster
#print axioms unknownHeader
#print axioms inactiveDependent
#print axioms noDeclaredEdge

end Mo2Graph

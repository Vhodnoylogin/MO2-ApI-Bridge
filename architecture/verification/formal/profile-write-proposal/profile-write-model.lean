import Std

namespace BridgeProfileWriteProposal

def mayAttemptDependent (profileCurrent prerequisiteObserved : Bool) : Bool :=
  profileCurrent && prerequisiteObserved

theorem refusedMasterPreventsDependent (profileCurrent : Bool) :
    mayAttemptDependent profileCurrent false = false := by
  cases profileCurrent <;> rfl

theorem changedProfilePreventsDependent (prerequisiteObserved : Bool) :
    mayAttemptDependent false prerequisiteObserved = false := by
  rfl

def inverseRestoresSaved (touched liveBefore savedBefore savedAfter : Bool) : Bool :=
  let inverseSaved := if touched then liveBefore else savedAfter
  inverseSaved == savedBefore

theorem matchingViewReversible (value : Bool) :
    inverseRestoresSaved true value value false = true := by
  cases value <;> rfl

theorem divergentViewUnsafe :
    inverseRestoresSaved true true false false = false := by
  rfl

theorem missingDiskOnlyInverse :
    inverseRestoresSaved false true true false = false := by
  rfl

end BridgeProfileWriteProposal

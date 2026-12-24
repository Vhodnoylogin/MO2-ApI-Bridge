from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'main'))
from plugin_mo2aibridge.loadorder import plugin_state_step_allowed



def test_dependency_step():
    observed = plugin_state_step_allowed(False, False, False)
    assert observed is False
    observed = plugin_state_step_allowed(True, False, False)
    assert observed is False
    observed = plugin_state_step_allowed(False, True, False)
    assert observed is False
    observed = plugin_state_step_allowed(True, True, False)
    assert observed is True
    observed = plugin_state_step_allowed(False, False, True)
    assert observed is True
    observed = plugin_state_step_allowed(True, False, True)
    assert observed is False
    observed = plugin_state_step_allowed(False, True, True)
    assert observed is True
    observed = plugin_state_step_allowed(True, True, True)
    assert observed is True


if __name__ == '__main__':
    test_dependency_step()

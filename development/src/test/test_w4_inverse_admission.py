from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'main'))
from plugin_mo2aibridge.loadorder import plugin_state_inverse_allowed



def test_inverse_admission():
    observed = plugin_state_inverse_allowed(False, False, False, False)
    assert observed is False
    observed = plugin_state_inverse_allowed(True, True, True, False)
    assert observed is False
    observed = plugin_state_inverse_allowed(True, True, False, True)
    assert observed is False
    observed = plugin_state_inverse_allowed(True, False, True, True)
    assert observed is False
    observed = plugin_state_inverse_allowed(False, True, True, True)
    assert observed is False
    observed = plugin_state_inverse_allowed(True, True, True, True)
    assert observed is True


if __name__ == '__main__':
    test_inverse_admission()

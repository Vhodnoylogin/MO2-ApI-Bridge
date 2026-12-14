from src.main.plugin_mo2aibridge.loadorder import plugin_state_step_allowed


def _agpk_same(observed, expected):
    if type(observed) is not type(expected):
        return False
    if type(expected) is list:
        return len(observed) == len(expected) and all(_agpk_same(a, b) for a, b in zip(observed, expected))
    if type(expected) is dict:
        return (all(type(key) is str for key in observed) and observed.keys() == expected.keys()
                and all(_agpk_same(observed[key], expected[key]) for key in expected))
    return observed == expected


def test_dependency_step():
    observed = plugin_state_step_allowed(False, False, False)
    assert _agpk_same(observed, False)
    observed = plugin_state_step_allowed(True, False, False)
    assert _agpk_same(observed, False)
    observed = plugin_state_step_allowed(False, True, False)
    assert _agpk_same(observed, False)
    observed = plugin_state_step_allowed(True, True, False)
    assert _agpk_same(observed, True)
    observed = plugin_state_step_allowed(False, False, True)
    assert _agpk_same(observed, True)
    observed = plugin_state_step_allowed(True, False, True)
    assert _agpk_same(observed, False)
    observed = plugin_state_step_allowed(False, True, True)
    assert _agpk_same(observed, True)
    observed = plugin_state_step_allowed(True, True, True)
    assert _agpk_same(observed, True)

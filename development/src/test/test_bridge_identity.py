from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'main'))
from plugin_mo2aibridge.vfsverify import identity_allowed


def test_bridge_identity():
    observed = identity_allowed(0, 0, 0)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(0, 0, 1)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(0, 1, 0)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(0, 1, 1)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(1, 0, 0)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(1, 0, 1)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(1, 1, 0)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(1, 1, 1)
    assert type(observed) is int and observed == 1
    observed = identity_allowed(2, 1, 1)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(1, 2, 1)
    assert type(observed) is int and observed == 0
    observed = identity_allowed(1, 1, 2)
    assert type(observed) is int and observed == 0


if __name__ == '__main__':
    test_bridge_identity()

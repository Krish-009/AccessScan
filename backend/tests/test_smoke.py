"""M0: proves the package is importable the way an installed copy would be."""

import accessscan


def test_package_exposes_version():
    assert accessscan.__version__ == "0.1.0"


def test_user_agent_matches_spec():
    assert accessscan.USER_AGENT == "AccessScan/0.1"

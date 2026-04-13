from __future__ import annotations

import os

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    run_live_tests = os.getenv("RUN_LIVE_API_TESTS") == "1"
    skip_network = os.getenv("SKIP_NETWORK") == "1"

    if run_live_tests and not skip_network:
        return

    reason = "Network tests skipped. Set RUN_LIVE_API_TESTS=1 to enable them."
    if skip_network:
        reason = "Network tests skipped because SKIP_NETWORK=1."
    marker = pytest.mark.skip(reason=reason)

    for item in items:
        if "network" in item.keywords:
            item.add_marker(marker)


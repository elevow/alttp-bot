import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--emulator",
        action="store_true",
        default=False,
        help="run tests that need a live BizHawk instance",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--emulator"):
        return
    skip = pytest.mark.skip(reason="needs a live emulator; pass --emulator to run")
    for item in items:
        if "needs_emulator" in item.keywords:
            item.add_marker(skip)

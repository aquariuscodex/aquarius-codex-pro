import sys

# Ensure importing aquarius_translator does not leave its global crash email excepthook active in pytest.
_ORIG_EXCEPTHOOK = sys.excepthook


def pytest_sessionstart(session):
    sys.excepthook = _ORIG_EXCEPTHOOK


def pytest_runtest_teardown(item, nextitem):
    if sys.excepthook is not _ORIG_EXCEPTHOOK:
        sys.excepthook = _ORIG_EXCEPTHOOK

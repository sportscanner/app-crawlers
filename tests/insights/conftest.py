import pytest


@pytest.fixture(autouse=True)
def no_snapshot_downloads(monkeypatch):
    """Bundled snapshots only. A real download runs in a background thread, which
    can finish during a later test and replace that test's data."""
    from sportscanner.insights import planning

    monkeypatch.setattr(planning, "_SNAPSHOT_RELEASE_URL", "")

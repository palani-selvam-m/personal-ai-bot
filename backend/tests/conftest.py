import pytest


@pytest.fixture(autouse=True)
def no_local_teams_install(monkeypatch, tmp_path):
    """Tests must not pick up a real Teams MCP installed under vendor/."""
    monkeypatch.setenv("TEAMS_MCP_DEFAULT", str(tmp_path / "missing.js"))

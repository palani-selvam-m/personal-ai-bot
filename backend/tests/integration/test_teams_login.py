import asyncio
import sys
from pathlib import Path

from assistant.config import Settings
from assistant.container import build_container
from assistant.infrastructure.sources import mcp, teams_auth

SERVER = str(Path(__file__).with_name("fake_teams_server.py"))


def test_login_keeps_one_process_until_signed_in(tmp_path, monkeypatch):
    fake = {"teams": {"transport": "stdio", "command": sys.executable, "args": [SERVER]}}
    monkeypatch.setattr(mcp, "server_configs", lambda *_: fake)
    monkeypatch.setattr(teams_auth, "POLL_SECONDS", 0.1)
    teams = build_container(Settings(_env_file=None, data_dir=tmp_path)).teams

    async def run():
        first = dict(await teams.start_login())
        for _ in range(100):
            if teams.login["state"] != "pending":
                break
            await asyncio.sleep(0.1)
        return first

    first = asyncio.run(run())
    assert (first["state"], first["code"]) == ("pending", "AB12")
    assert teams.login["state"] == "connected"

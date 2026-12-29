"""The Teams sign-in is in a file only while the connector runs.

`store.js` here works like the connector's: a file of its own that only its own code can read.
"""

import asyncio
import json
import shutil

import pytest

from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.teams_folder import (
    WRITE,
    TeamsFolder,
    run_connector,
    sign_in_file,
)

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
STORE = """
import fs from 'node:fs'; import path from 'node:path';
const dir = path.join(process.env.APPDATA, 'teams-personal-mcp');
const file = path.join(dir, 'tokens.enc');
export const readStore = () => { try {
  return JSON.parse(Buffer.from(fs.readFileSync(file, 'utf8'), 'base64')); } catch { return {}; } };
export const writeStore = (o) => { fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(file, Buffer.from(JSON.stringify(o)).toString('base64')); };
"""


@pytest.fixture
def made(tmp_path):
    source = tmp_path / "connector" / "src"
    source.mkdir(parents=True)
    (source / "store.js").write_text(STORE)
    (tmp_path / "connector" / "package.json").write_text('{"type": "module"}')
    script = str(source / "index.js")
    store = TokenStore(tmp_path / "vault")
    folder = tmp_path / "in_use"

    def connector_writes(value):
        run_connector(script, folder, WRITE, json.dumps(value))

    return TeamsFolder(folder, script, store), store, folder, connector_writes


def test_a_sign_in_is_stored_renewed_and_removed(made):
    teams, store, folder, connector_writes = made

    async def test():
        async with teams.open():
            assert sign_in_file(folder) is None
            connector_writes({"refresh": "first", "name": "Ümit"})
        assert store.load("teams") == {"refresh": "first", "name": "Ümit"}
        assert teams.signed_in and not folder.exists()

        async with teams.open():
            assert sign_in_file(folder)
            async with teams.open():  # two at once share the folder
                connector_writes({"refresh": "second"})
            assert store.load("teams") == {"refresh": "second"}
            assert folder.exists()
        assert not folder.exists()

        async with teams.open():
            sign_in_file(folder).unlink()  # signed out
        assert not teams.signed_in

    asyncio.run(test())


def test_an_unreadable_file_does_not_end_the_sign_in(made):
    teams, store, folder, connector_writes = made
    store.save("teams", {"refresh": "r"})

    async def test():
        async with teams.open():
            sign_in_file(folder).write_text("half a fi")
        assert store.load("teams") == {"refresh": "r"}
        with pytest.raises(ConnectionError):
            async with teams.open():
                connector_writes({"refresh": "new"})
                raise ConnectionError("the connector stopped")
        assert store.load("teams") == {"refresh": "new"} and not folder.exists()

    asyncio.run(test())

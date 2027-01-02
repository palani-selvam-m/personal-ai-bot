"""The Teams connector keeps its sign-in in a file. This gives it one only while it runs.

Its file is tied to one computer and Windows user. So the connector's own code reads and writes
it, and what is stored in between works on any computer, encrypted with the app's key.
"""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from assistant.application.ports.arrivals import SignInEnded
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.token_store import TokenStore

NAME = "teams"
READ = "import(process.argv[1]).then(s => process.stdout.write(JSON.stringify(s.readStore())))"
WRITE = (
    "import(process.argv[1]).then(s => "
    "s.writeStore(JSON.parse(require('node:fs').readFileSync(0, 'utf8'))))"
)

TOKEN = """import(process.argv[1]).then((a) => a.getSkypeToken()).then(
  (t) => ({ token: t.token, ends: t.expiresAt }),
  (e) => ({ ended: Boolean(e.authExpired) || /^Not signed in/.test(e.message) }),
).then((said) => process.stdout.write(JSON.stringify(said)))"""


def user_folder(root: Path, owner: str) -> Path:
    return root / hashlib.sha256(owner.encode()).hexdigest()[:24]


def environment(folder: Path) -> dict[str, str]:
    """Where the connector looks for its folder: on Windows, and everywhere else."""
    return {"APPDATA": str(folder), "HOME": str(folder)}


def run_connector(
    script: str, folder: Path, code: str, given: str = "", part: str = "store.js"
) -> str:
    module = Path(script).with_name(part)
    if not module.is_file():
        raise DomainError("This version of the Teams connector is not supported. See README.")
    done = subprocess.run(
        ["node", "-e", code, module.resolve().as_uri()],
        input=given,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, **environment(folder)},
    )
    if done.returncode:  # its output could quote the sign-in
        raise DomainError("The Teams sign-in could not be read or written.")
    return done.stdout


def sign_in_file(folder: Path) -> Path | None:
    return next(folder.glob("*teams-personal-mcp/tokens.enc"), None)


class TeamsFolder:
    def __init__(self, folder: Path, script: str, store: TokenStore) -> None:
        self._folder = folder
        self._script = script
        self._store = store
        self._lock = asyncio.Lock()
        self._open = 0  # connectors running now; they share the folder
        self._kept: bytes | None = None  # the file as it was last stored

    @property
    def signed_in(self) -> bool:
        return self._store.load(NAME) is not None

    async def token(self) -> tuple[str, float]:
        """For asking Teams directly for a short time, and when that ends. The sign-in behind it is
        renewed here like by a running connector, and never leaves this folder."""
        async with self.open():
            said = json.loads(
                await asyncio.to_thread(
                    run_connector, self._script, self._folder, TOKEN, part="auth.js"
                )
            )
        if "token" in said:
            return said["token"], said["ends"] / 1000
        if said["ended"]:
            raise SignInEnded(
                "Your Teams session has expired. Please disconnect Teams and connect it again."
            )
        raise ConnectionError("Teams gave no token.")

    @asynccontextmanager
    async def open(self) -> AsyncIterator[None]:
        async with self._lock:
            if not self._open:
                await asyncio.to_thread(self._put_back)
            self._open += 1
        try:
            yield
        finally:
            async with self._lock:
                self._open -= 1
                try:
                    await asyncio.to_thread(self._keep)
                finally:
                    if not self._open:
                        shutil.rmtree(self._folder, ignore_errors=True)

    def _put_back(self) -> None:
        shutil.rmtree(self._folder, ignore_errors=True)  # left by a crash
        self._folder.mkdir(parents=True)
        saved = self._store.load(NAME, fresh=True)
        if saved:
            run_connector(self._script, self._folder, WRITE, json.dumps(saved))
        self._kept = self._file()

    def _keep(self) -> None:
        """The connector renews its sign-in while it runs, and removes it on signing out."""
        now = self._file()
        if now == self._kept:
            return
        if now is None:
            self._store.delete(NAME)
        elif saved := json.loads(run_connector(self._script, self._folder, READ)):
            self._store.save(NAME, saved)
        self._kept = now

    def _file(self) -> bytes | None:
        file = sign_in_file(self._folder)
        return file.read_bytes() if file else None

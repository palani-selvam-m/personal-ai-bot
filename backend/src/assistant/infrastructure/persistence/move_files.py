"""Moves the connections that earlier versions kept in files on this computer to the database."""

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

import asyncpg

from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.persistence.vault import APP, write
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.teams_folder import (
    NAME,
    READ,
    run_connector,
    sign_in_file,
    user_folder,
)

MOVED = ".moved"


async def move_files(postgres: Postgres, store: TokenStore, folder: Path, teams: str) -> list[str]:
    """Copies all or nothing, and only then renames the files, so that it happens once.

    What the database already has is newer, and stays. Returns what was moved, without values.
    """
    old = TokenStore(folder)  # with the key they were written with
    users, found, files = _read_users(folder, old)
    for file in sorted(folder.glob("*.token")):
        found.append((APP, file.stem, old.load(file.stem)))
        files.append(file)
    for email in dict.fromkeys([*users, *(owner for owner, *_ in found if owner)]):
        used = user_folder(folder / "teams", email)
        if sign_in_file(used):
            if not teams:
                raise DomainError("Install the Teams connector first, to move its sign-ins.")
            if saved := json.loads(run_connector(teams, used, READ)):
                found.append((email, NAME, saved))
            files.append(used)

    moved = []
    async with postgres.system_connection() as db:
        ids = {APP: APP}
        for email in dict.fromkeys([*users, *(owner for owner, *_ in found if owner)]):
            ids[email] = await _user(db, email, users.get(email))
        there = {
            (str(row["owner"]), row["name"])
            for row in await db.fetch(
                "select user_id::text as owner, name from connections "
                "union all select '', name from app_connections"
            )
        }
        for owner, name, value in found:
            if (ids[owner], name) not in there:
                await write(db, ids[owner], name, store.seal(json.dumps(value)))
                moved.append(f"{owner or 'the app'}: {name}")
    for file in files:
        target = file.with_name(file.name + MOVED)
        if target.exists():
            remove(target)
        file.rename(target)
    return moved


async def _user(db: asyncpg.Connection, email: str, known: tuple | None) -> str:
    """Whom this address belongs to. Someone new has to be confirmed by the ERP to get in."""
    found = await db.fetchval(
        "select user_id from logins where email = $1 union "
        "select id from app_users where email = $1 limit 1",
        email,
    )
    if not found:
        found = await db.fetchval("insert into app_users (email) values ($1) returning id", email)
        if known:
            first, last, done = known
            await db.execute(
                "update app_users set first_sign_in = $2, last_sign_in = $3, setup_done = $4 "
                "where id = $1",
                found,
                first,
                last,
                done,
            )
    return str(found)


def remove_moved(folder: Path) -> int:
    """Deletes the copies that `move_files` left."""
    left = [*folder.glob(f"*{MOVED}"), *(folder / "teams").glob(f"*{MOVED}")]
    for file in left:
        remove(file)
    return len(left)


def remove(path: Path) -> None:
    shutil.rmtree(path) if path.is_dir() else path.unlink()


def _read_users(folder: Path, old: TokenStore) -> tuple[dict, list, list[Path]]:
    file = folder / "app.db"
    if not file.is_file():
        return {}, [], []
    db = sqlite3.connect(file)
    try:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("select name from sqlite_master")}
        users = {
            row["email"]: (
                datetime.fromisoformat(row["first_sign_in"]),
                datetime.fromisoformat(row["last_sign_in"]),
                "setup_done" in row.keys() and bool(row["setup_done"]),
            )
            for row in (db.execute("select * from users") if "users" in tables else [])
        }
        found = [
            (row["owner"], row["name"], old.open(row["value"]))
            for row in (db.execute("select * from connections") if "connections" in tables else [])
        ]
    finally:
        db.close()
    return users, found, [file]

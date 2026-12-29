"""Users and connections in a real database. See test_persistence.py for the server it needs."""

import json
import sqlite3
import time

import pytest

from assistant.domain.entities.identity import Login
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence import vault as vault_module
from assistant.infrastructure.persistence.move_files import move_files, remove_moved
from assistant.infrastructure.persistence.vault import Vault, VaultTokenStore
from assistant.infrastructure.security.token_store import TokenStore
from tests.integration.test_persistence import ID, needs_server, with_database

A, B = ID["asha"], ID["ravi"]
OLD = "old@example.com"


@needs_server
def test_connections_belong_to_a_user_and_are_encrypted(tmp_path):
    async def test(database):
        first, second = Vault(database._url), Vault(database._url)  # two servers
        try:
            stores = {e: VaultTokenStore(first, tmp_path, owner=e) for e in (A, B, "")}
            assert first.identity(A).setup_done is False
            first.finish_setup(A)
            assert second.identity(A).setup_done and not second.identity(B).setup_done

            stores[A].save("erp_token", {"access_token": "very-secret"})
            stores[A].save("erp_token", {"access_token": "very-secret-2"})
            stores[B].save("gmail", {"token": "b"})
            stores[""].save("erp", {"url": "https://erp.example"})
            elsewhere = VaultTokenStore(second, tmp_path, owner=A)
            assert elsewhere.load("erp_token") == {"access_token": "very-secret-2"}
            assert (elsewhere.load("gmail"), stores[B].load("erp_token")) == (None, None)
            assert stores[""].load("erp") == {"url": "https://erp.example"}

            stores[A].save("erp_token", {"access_token": "renewed"})
            assert elsewhere.load("erp_token") == {"access_token": "very-secret-2"}  # a moment
            assert elsewhere.load("erp_token", fresh=True) == {"access_token": "renewed"}
            stores[A].delete("erp_token")
            assert stores[A].load("erp_token") is None

            stores[A].save("outlook", {"t": "very-secret"})
            async with database.system_connection() as db:
                rows = await db.fetch("select value from connections")
                assert len(rows) == 2 and not any("secret" in r["value"] for r in rows)
                open_tables = await db.fetch(
                    "select relname from pg_class where relkind = 'r' and not relrowsecurity "
                    "and relnamespace = 'public'::regnamespace"
                )
                assert open_tables == []
                await db.execute("delete from app_users where id = $1", A)
                assert await db.fetchval("select count(*) from connections") == 1
        finally:
            first.close()
            second.close()

    with_database(test)


@needs_server
def test_a_short_outage_keeps_what_was_read(tmp_path, monkeypatch):
    async def test(database):
        vault = Vault(database._url)
        try:
            store = VaultTokenStore(vault, tmp_path, owner=A)
            store.save("gmail", {"token": "t"})
            assert store.load("gmail")
            monkeypatch.setattr(vault_module, "FRESH", 0)

            async def down(owner):
                raise DomainError("away")

            monkeypatch.setattr(vault, "_fetch", down)
            time.sleep(0.02)
            assert store.load("gmail") == {"token": "t"}
            with pytest.raises(DomainError):
                store.load("gmail", fresh=True)
            with pytest.raises(DomainError):
                VaultTokenStore(vault, tmp_path, owner=B).load("gmail")
        finally:
            vault.close()

    with_database(test)


@needs_server
def test_old_files_move_once(tmp_path):
    async def test(database):
        old = TokenStore(tmp_path)
        old.save("erp", {"url": "https://erp.example"})
        file = sqlite3.connect(tmp_path / "app.db")
        file.executescript(
            "create table users (email text, provider text, first_sign_in text, last_sign_in text,"
            " setup_done integer);"
            "create table connections (owner text, name text, account text, value text,"
            " updated_at text);"
        )
        when = "2026-12-01T10:00:00+00:00"
        file.execute("insert into users values (?, 'google', ?, ?, 1)", (OLD, when, when))
        for name in ("gmail", "erp_token"):
            value = old.seal(json.dumps({"token": name}))
            row = (OLD, name, value, when)
            file.execute("insert into connections values (?, ?, '', ?, ?)", row)
        file.commit()
        file.close()

        vault = Vault(database._url)
        try:
            key = "0" * 43 + "="  # not the one the files were written with
            store = VaultTokenStore(vault, tmp_path, key)
            async with database.system_connection() as db:
                add = "insert into app_users (email) values ($1) returning id"
                user = str(await db.fetchval(add, OLD))
            mine = VaultTokenStore(vault, tmp_path, key, user)
            mine.save("gmail", {"token": "newer"})
            moved = await move_files(database, store, tmp_path, "")
            assert moved == [f"{OLD}: erp_token", "the app: erp"]
            assert vault.from_before(Login("google", "1", OLD)).id == user
            assert mine.load("erp_token", fresh=True) == {"token": "erp_token"}
            assert mine.load("gmail") == {"token": "newer"}
            assert store.load("erp") == {"url": "https://erp.example"}

            mine.delete("erp_token")
            assert await move_files(database, store, tmp_path, "") == []
            assert mine.load("erp_token") is None
            assert remove_moved(tmp_path) == 2
            assert [f.name for f in tmp_path.iterdir()] == ["secret.key"]
        finally:
            vault.close()

    with_database(test)

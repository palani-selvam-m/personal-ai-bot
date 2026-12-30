from datetime import UTC, datetime, timedelta

import pytest
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources import gmail as gmail_module
from assistant.infrastructure.sources.gmail import Gmail


def make(tmp_path, expires_in_minutes):
    settings = Settings(
        _env_file=None, data_dir=tmp_path, google_client_id="id", google_client_secret="secret"
    )
    store = TokenStore(tmp_path)
    expiry = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=expires_in_minutes)
    store.save("gmail", {"token": "t", "refresh_token": "r", "expiry": expiry.isoformat()})
    return Gmail(settings, ConnectionConfig(settings, store), store)


def test_a_valid_access_token_is_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(Credentials, "refresh", lambda *_: pytest.fail("refreshed too early"))
    monkeypatch.setattr(gmail_module, "build", lambda *_, **__: "service")
    assert make(tmp_path, 30)._service() == "service"


@pytest.mark.parametrize(("error", "kept"), [("invalid_grant: expired", False), ("timeout", True)])
def test_only_an_ended_sign_in_is_removed(tmp_path, monkeypatch, error, kept):
    def refuse(*_):
        raise RefreshError(error)

    monkeypatch.setattr(Credentials, "refresh", refuse)
    gmail = make(tmp_path, -5)
    with pytest.raises((DomainError, RefreshError)):
        gmail._service()
    assert gmail.connected is kept
    assert gmail.broken is not kept


def test_a_sign_in_of_another_google_client_is_shown_as_broken_until_it_works(
    tmp_path, monkeypatch
):
    def refuse(*_):
        raise RefreshError("unauthorized_client: Unauthorized")

    monkeypatch.setattr(Credentials, "refresh", refuse)
    gmail = make(tmp_path, -5)
    with pytest.raises(DomainError, match="Connect again"):
        gmail._service()
    assert gmail.connected and gmail.broken
    monkeypatch.setattr(Credentials, "refresh", lambda *_: None)
    monkeypatch.setattr(gmail_module, "build", lambda *_, **__: "service")
    assert gmail._service() == "service" and not gmail.broken

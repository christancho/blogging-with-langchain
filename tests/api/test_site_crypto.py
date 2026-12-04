import pytest
from cryptography.fernet import Fernet

from api.site_crypto import SiteKeyError, decrypt_secret, encrypt_secret


def test_round_trip(monkeypatch):
    monkeypatch.setenv("SITES_ENCRYPTION_KEY", Fernet.generate_key().decode())
    token = encrypt_secret("abc123:deadbeef")
    assert token != "abc123:deadbeef"
    assert "deadbeef" not in token
    assert decrypt_secret(token) == "abc123:deadbeef"


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("SITES_ENCRYPTION_KEY", raising=False)
    with pytest.raises(SiteKeyError, match="SITES_ENCRYPTION_KEY"):
        encrypt_secret("x")


def test_wrong_key_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("SITES_ENCRYPTION_KEY", Fernet.generate_key().decode())
    token = encrypt_secret("x")
    monkeypatch.setenv("SITES_ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(SiteKeyError, match="SITES_ENCRYPTION_KEY"):
        decrypt_secret(token)


def test_malformed_key_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("SITES_ENCRYPTION_KEY", "not-a-fernet-key")
    with pytest.raises(SiteKeyError, match="SITES_ENCRYPTION_KEY"):
        encrypt_secret("x")

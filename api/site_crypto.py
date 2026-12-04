"""Encryption for per-site secrets (Ghost Admin API keys) stored in Postgres.

Uses Fernet with one key from the SITES_ENCRYPTION_KEY env var. The key is
infrastructure (Infisical); losing it means re-entering every site's Admin key.
"""
import os

from cryptography.fernet import Fernet, InvalidToken

KEY_ENV = "SITES_ENCRYPTION_KEY"


class SiteKeyError(RuntimeError):
    """SITES_ENCRYPTION_KEY is missing, malformed, or doesn't match stored data."""


def _fernet() -> Fernet:
    """Build the Fernet cipher from SITES_ENCRYPTION_KEY.

    Returns:
        A Fernet instance.

    Raises:
        SiteKeyError: If the env var is unset or not a valid Fernet key.
    """
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        raise SiteKeyError(f"{KEY_ENV} is not set; it is required to store or read site credentials")
    try:
        return Fernet(key.encode())
    except ValueError as e:
        raise SiteKeyError(f"{KEY_ENV} is not a valid Fernet key: {e}") from e


def encrypt_secret(plain: str) -> str:
    """Encrypt a secret for storage.

    Args:
        plain: The secret in clear text.

    Returns:
        The Fernet token as a str.
    """
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    """Decrypt a stored secret.

    Args:
        token: A Fernet token produced by encrypt_secret.

    Returns:
        The secret in clear text.

    Raises:
        SiteKeyError: If the key is missing/invalid or doesn't match the token.
    """
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise SiteKeyError(f"Could not decrypt a site secret: {KEY_ENV} does not match the stored data") from e

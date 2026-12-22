"""Credential storage interface extracted from ``main_1.0.6.py`` for Android.

The interface covers the keyring adapter used by the real app:
``set_secret(namespace, identifier, value)``, ``get_secret(namespace,
identifier)``, ``delete_secret(namespace, identifier)`` and
``CredentialStoreError``, with the same stable hashed account name.

``main_1.0.6.py`` is unchanged. ``DesktopCredentialBackend`` in
``desktop_credential_backend.py`` keeps the existing keyring behaviour
(timeout, locked Secret Service probe, readback verification and
compensation). ``AndroidCredentialBackend`` stores AES-GCM ciphertext in
app-private SharedPreferences with the key in Android Keystore. It raises
``CredentialStoreError`` if the Keystore bridge or storage fails and never
falls back to plaintext.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod

SERVICE_NAME = "RBC Community Map"


class CredentialStoreError(RuntimeError):
    """Raised when the configured credential store cannot be used."""


def account_name(namespace: str, identifier: str) -> str:
    """Return the stable, non-sensitive account name used by the keyring."""
    digest = hashlib.sha256(f"{namespace}\0{identifier}".encode()).hexdigest()
    return f"{namespace}:{digest}"


class CredentialBackend(ABC):
    """Storage operations the real app needs for passwords and cookies."""

    # True when the backend refuses plaintext storage on any failure.
    no_plaintext_fallback = False

    @abstractmethod
    def set_secret(self, namespace: str, identifier: str, value: str) -> None:
        """Store a secret and verify that it can be read back."""

    @abstractmethod
    def get_secret(self, namespace: str, identifier: str) -> str | None:
        """Return a secret, or ``None`` when no entry exists."""

    @abstractmethod
    def delete_secret(self, namespace: str, identifier: str) -> None:
        """Delete a secret; deleting an absent secret succeeds."""


def __getattr__(name: str):
    """Load the desktop backend only when it is requested."""
    if name in {"DesktopCredentialBackend", "KEYRING_TIMEOUT"}:
        import desktop_credential_backend

        return getattr(desktop_credential_backend, name)
    raise AttributeError(name)


class AndroidCredentialBackend(CredentialBackend):
    """Android Keystore-backed credential storage.

    The Java helper ``AndroidCredentialVault`` keeps a non-exportable AES key
    in Android Keystore, encrypts values with AES-GCM and writes only the
    ciphertext to app-private SharedPreferences. If pyjnius, the helper class,
    the Keystore key or decryption fails, operations raise
    ``CredentialStoreError``; nothing is written in plaintext.
    """

    no_plaintext_fallback = True
    VAULT_CLASS = "org.rbcmap.credentials.AndroidCredentialVault"

    def __init__(self, vault: object | None = None):
        if vault is None:
            try:
                from jnius import autoclass
            except Exception as exc:
                raise CredentialStoreError(
                    f"Android Keystore bridge (pyjnius) is unavailable: {exc}"
                ) from exc
            try:
                vault = autoclass(self.VAULT_CLASS)
            except Exception as exc:
                raise CredentialStoreError(
                    f"Android Keystore vault class is unavailable: {exc}"
                ) from exc
        self._vault = vault

    @staticmethod
    def _validate_value(value: object) -> str:
        if not isinstance(value, str) or not value:
            raise CredentialStoreError("refusing to store an empty or non-text secret")
        return value

    @staticmethod
    def _account(namespace: str, identifier: str) -> str:
        if not isinstance(namespace, str) or not isinstance(identifier, str):
            raise CredentialStoreError("credential namespace and identifier must be text")
        return account_name(namespace, identifier)

    def _restore(self, account: str, previous: str | None) -> None:
        """Best-effort rollback after a failed write; ignore rollback errors."""
        try:
            if previous is None:
                self._vault.deleteSecret(account)
            else:
                self._vault.setSecret(account, previous)
        except Exception:
            pass

    def set_secret(self, namespace: str, identifier: str, value: str) -> None:
        """Encrypt and store a secret, verify it, and roll back on failure."""
        value = self._validate_value(value)
        account = self._account(namespace, identifier)
        try:
            previous = self._vault.getSecret(account)
        except Exception as exc:
            raise CredentialStoreError(
                f"Android Keystore storage unavailable: {exc}"
            ) from exc
        try:
            self._vault.setSecret(account, value)
            if self._vault.getSecret(account) != value:
                raise CredentialStoreError(
                    "Android Keystore write verification failed"
                )
        except Exception as exc:
            self._restore(account, previous)
            if isinstance(exc, CredentialStoreError):
                raise
            raise CredentialStoreError(
                f"Android Keystore storage unavailable: {exc}"
            ) from exc

    def get_secret(self, namespace: str, identifier: str) -> str | None:
        """Return a secret, or ``None`` when absent; decryption errors raise."""
        account = self._account(namespace, identifier)
        try:
            return self._vault.getSecret(account)
        except Exception as exc:
            raise CredentialStoreError(
                f"Android Keystore storage unavailable: {exc}"
            ) from exc

    def delete_secret(self, namespace: str, identifier: str) -> None:
        """Delete a secret and verify that it is gone."""
        account = self._account(namespace, identifier)
        try:
            self._vault.deleteSecret(account)
            if self._vault.getSecret(account) is not None:
                raise CredentialStoreError(
                    "Android Keystore delete verification failed"
                )
        except Exception as exc:
            if isinstance(exc, CredentialStoreError):
                raise
            raise CredentialStoreError(
                f"Android Keystore storage unavailable: {exc}"
            ) from exc

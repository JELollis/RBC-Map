"""Host checks for the credential interface and both backends.

Run with the host build venv:

    /home/jonathan/rbc-android/env/bin/python \
        experiments/android/check_credential_backend.py

Desktop keyring behaviour is checked with a fake keyring. Android Keystore
storage is checked with a fake Java vault; the real Android Keystore path is
tested on the device by the probe. No real credentials are read or written.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from credential_backend import (  # noqa: E402
    AndroidCredentialBackend,
    CredentialStoreError,
)
from desktop_credential_backend import DesktopCredentialBackend  # noqa: E402


class FakeKeyring:
    """In-memory keyring for desktop backend checks."""

    values: dict[tuple[str, str], str] = {}
    available = True
    corrupt_write = False
    corrupt_read = False

    @classmethod
    def get_keyring(cls):
        return cls

    @classmethod
    def set_password(cls, service: str, account: str, value: str) -> None:
        if not cls.available:
            raise RuntimeError("simulated unavailable keyring")
        if cls.corrupt_write:
            # Only the next write is bad so compensation can restore the old value.
            cls.corrupt_write = False
            cls.values[(service, account)] = value + "-corrupt"
        else:
            cls.values[(service, account)] = value

    @classmethod
    def get_password(cls, service: str, account: str) -> str | None:
        if not cls.available:
            raise RuntimeError("simulated unavailable keyring")
        value = cls.values.get((service, account))
        if cls.corrupt_read and value is not None:
            return value + "-corrupt"
        return value

    @classmethod
    def delete_password(cls, service: str, account: str) -> None:
        if not cls.available:
            raise RuntimeError("simulated unavailable keyring")
        del cls.values[(service, account)]


class HangingKeyring(FakeKeyring):
    """Keyring whose read never answers within the backend timeout."""

    @classmethod
    def get_password(cls, service: str, account: str) -> str | None:
        time.sleep(1.0)
        return None


class FakeVault:
    """Fake of the Java AndroidCredentialVault static methods."""

    def __init__(self):
        self.values: dict[str, str] = {}
        self.fail_set = False
        self.fail_get = False
        self.fail_delete = False
        self.corrupt_set = False
        self.set_calls = 0

    def setSecret(self, account: str, value: str) -> None:
        self.set_calls += 1
        if self.fail_set:
            raise RuntimeError("simulated keystore failure")
        if self.corrupt_set:
            # Only the next write is bad so rollback can restore the old value.
            self.corrupt_set = False
            self.values[account] = value + "-corrupt"
        else:
            self.values[account] = value

    def getSecret(self, account: str) -> str | None:
        if self.fail_get:
            raise RuntimeError("simulated keystore read failure")
        return self.values.get(account)

    def deleteSecret(self, account: str) -> None:
        if self.fail_delete:
            raise RuntimeError("simulated keystore delete failure")
        self.values.pop(account, None)


def check_desktop() -> None:
    """Desktop keyring backend keeps the existing behaviour."""
    FakeKeyring.values.clear()
    FakeKeyring.available = True
    FakeKeyring.corrupt_write = False
    FakeKeyring.corrupt_read = False
    backend = DesktopCredentialBackend(keyring_module=FakeKeyring)
    assert backend.no_plaintext_fallback is False

    backend.set_secret("ns", "id", "secret")
    assert backend.get_secret("ns", "id") == "secret"
    backend.set_secret("ns", "id", "new-secret")
    assert backend.get_secret("ns", "id") == "new-secret"
    backend.delete_secret("ns", "id")
    assert backend.get_secret("ns", "id") is None
    backend.delete_secret("ns", "id")  # already absent is fine

    try:
        backend.set_secret("ns", "id", "")
    except CredentialStoreError:
        pass
    else:
        raise AssertionError("an empty secret must be rejected")

    FakeKeyring.available = False
    try:
        backend.get_secret("ns", "id")
    except CredentialStoreError:
        pass
    else:
        raise AssertionError("an unavailable keyring must raise")
    FakeKeyring.available = True

    # A failed readback restores the previous value.
    FakeKeyring.values.clear()
    backend.set_secret("ns", "id", "old")
    FakeKeyring.corrupt_write = True
    try:
        backend.set_secret("ns", "id", "new")
    except CredentialStoreError as exc:
        assert "verification failed" in str(exc)
    else:
        raise AssertionError("a mismatched write must raise")
    FakeKeyring.corrupt_write = False
    assert backend.get_secret("ns", "id") == "old"

    if sys.platform.startswith("linux"):
        hanging = DesktopCredentialBackend(
            keyring_module=HangingKeyring, timeout=0.1
        )
        try:
            hanging.get_secret("ns", "id")
        except CredentialStoreError as exc:
            assert "did not respond" in str(exc)
        else:
            raise AssertionError("a hung keyring must raise")
        try:
            hanging.get_secret("ns", "id")
        except CredentialStoreError as exc:
            assert "timed out earlier" in str(exc)
        else:
            raise AssertionError("a quarantined keyring must raise")


def check_android_failure_modes() -> None:
    """Android backend never falls back to plaintext on failure."""
    # No pyjnius on the host: construction must raise, not fall back.
    try:
        AndroidCredentialBackend()
    except CredentialStoreError:
        pass
    else:
        raise AssertionError("missing Android Keystore bridge must raise")

    vault = FakeVault()
    backend = AndroidCredentialBackend(vault=vault)
    assert backend.no_plaintext_fallback is True

    assert backend.get_secret("ns", "id") is None
    backend.set_secret("ns", "id", "secret")
    assert backend.get_secret("ns", "id") == "secret"
    assert vault.values
    backend.set_secret("ns", "id", "new-secret")
    assert backend.get_secret("ns", "id") == "new-secret"
    backend.delete_secret("ns", "id")
    assert backend.get_secret("ns", "id") is None
    backend.delete_secret("ns", "id")

    # Empty and non-text values are rejected before touching the vault.
    before = vault.set_calls
    for bad in ("", None, 123):
        try:
            backend.set_secret("ns", "id", bad)
        except CredentialStoreError:
            pass
        else:
            raise AssertionError(f"bad secret {bad!r} must be rejected")
    assert vault.set_calls == before

    # Namespaces and identifiers remain isolated.
    backend.set_secret("one", "same", "alpha")
    backend.set_secret("two", "same", "beta")
    assert backend.get_secret("one", "same") == "alpha"
    assert backend.get_secret("two", "same") == "beta"
    backend.delete_secret("one", "same")
    backend.delete_secret("two", "same")

    # A failed write leaves nothing behind and raises.
    failing = AndroidCredentialBackend(vault=FakeVault())
    failing._vault.fail_set = True
    try:
        failing.set_secret("ns", "id", "secret")
    except CredentialStoreError:
        pass
    else:
        raise AssertionError("a failed Keystore write must raise")
    failing._vault.fail_set = False
    assert failing.get_secret("ns", "id") is None

    # A failed read is an error, not "no secret".
    failing._vault.fail_get = True
    try:
        failing.get_secret("ns", "id")
    except CredentialStoreError:
        pass
    else:
        raise AssertionError("a Keystore read failure must raise")

    # A mismatched readback restores the previous value.
    mixed = FakeVault()
    mixed_backend = AndroidCredentialBackend(vault=mixed)
    mixed_backend.set_secret("ns", "id", "old")
    mixed.corrupt_set = True
    try:
        mixed_backend.set_secret("ns", "id", "new")
    except CredentialStoreError as exc:
        assert "verification failed" in str(exc)
    else:
        raise AssertionError("a mismatched Keystore write must raise")
    mixed.corrupt_set = False
    assert mixed_backend.get_secret("ns", "id") == "old"

    # A failed delete raises and keeps the entry readable.
    mixed.fail_delete = True
    try:
        mixed_backend.delete_secret("ns", "id")
    except CredentialStoreError:
        pass
    else:
        raise AssertionError("a failed Keystore delete must raise")
    mixed.fail_delete = False
    assert mixed_backend.get_secret("ns", "id") == "old"

    # A failed delete readback raises instead of reporting success.
    mixed_backend.delete_secret("ns", "id")
    assert mixed_backend.get_secret("ns", "id") is None


def main() -> int:
    check_desktop()
    check_android_failure_modes()
    print("credential interface checks passed (desktop keyring and Android Keystore)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

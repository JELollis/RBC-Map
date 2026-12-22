"""Desktop keyring implementation of the credential interface.

Copied behaviour from ``main_1.0.6.py`` so the existing desktop credential
store stays unchanged: Linux keyring timeout and quarantine, locked Secret
Service preflight, readback verification and write compensation.
``main_1.0.6.py`` is not modified.
"""

from __future__ import annotations

import sys
from concurrent.futures import Future, TimeoutError
from threading import Event, Lock, RLock, Thread

from credential_backend import (
    SERVICE_NAME,
    CredentialBackend,
    CredentialStoreError,
    account_name,
)

KEYRING_TIMEOUT = 3


class DesktopCredentialBackend(CredentialBackend):
    """Operating-system keyring implementation matching main_1.0.6.py."""

    def __init__(self, keyring_module=None, timeout: int = KEYRING_TIMEOUT):
        if keyring_module is None:
            import keyring as keyring_module
        self._keyring = keyring_module
        self._timeout = timeout
        self._linux_keyring_lock = Lock()
        self._linux_keyring_disabled = False

    def _username(self, namespace: str, identifier: str) -> str:
        """Return a stable, non-sensitive keyring account name."""
        return account_name(namespace, identifier)

    def _probe_secret_service_backend(self, backend) -> None:
        """Check one Secret Service collection without creating or unlocking it."""
        try:
            import secretstorage
        except ImportError as exc:
            raise CredentialStoreError(
                "Secret Service requires SecretStorage and its dependencies."
            ) from exc

        with secretstorage.dbus_init() as bus:
            collection = secretstorage.Collection(
                bus,
                getattr(
                    backend,
                    "preferred_collection",
                    "/org/freedesktop/secrets/aliases/default",
                ),
            )
            if collection.is_locked():
                raise CredentialStoreError(
                    "Unlock the Secret Service collection before using saved credentials."
                )

    def _require_unlocked_secret_service(
        self, _operation_name=None, service=None, account=None
    ) -> None:
        """Check Secret Service before a chained read can fall through to it."""
        backend = self._keyring.get_keyring()
        if type(backend).__module__ == "keyring.backends.SecretService":
            self._probe_secret_service_backend(backend)
            return
        if type(backend).__module__ != "keyring.backends.chainer":
            return
        for candidate in getattr(backend, "backends", ()):
            if type(candidate).__module__ == "keyring.backends.SecretService":
                self._probe_secret_service_backend(candidate)
                return
            get_password = getattr(candidate, "get_password", None)
            if (
                get_password is not None
                and get_password(service, account) is not None
            ):
                return

    def _run_keyring(self, operation, on_timeout=None, preflight=None):
        """Bound Linux keyring calls and quarantine a backend that hangs."""
        if not sys.platform.startswith("linux"):
            return operation()

        with self._linux_keyring_lock:
            if self._linux_keyring_disabled:
                raise CredentialStoreError(
                    "OS credential store timed out earlier. Restart the app to retry."
                )
            result = Future()

            def run():
                """Deliver the background operation's result to the waiting thread."""
                try:
                    if preflight is None:
                        self._require_unlocked_secret_service()
                    else:
                        self._require_unlocked_secret_service(*preflight)
                    result.set_result(operation())
                except Exception as error:
                    result.set_exception(error)

            Thread(target=run, daemon=True).start()
            try:
                return result.result(timeout=self._timeout)
            except TimeoutError as exc:
                if on_timeout is not None and on_timeout():
                    return result.result()
                self._linux_keyring_disabled = True
                raise CredentialStoreError(
                    "OS credential store did not respond. Check Secret Service and "
                    "restart the app."
                ) from exc

    def set_secret(self, namespace: str, identifier: str, value: str) -> None:
        """Store a secret and verify that the keyring can read it back."""
        if not isinstance(value, str) or not value:
            raise CredentialStoreError("refusing to store an empty or non-text secret")
        account = self._username(namespace, identifier)
        abandoned = Event()
        state_lock = RLock()
        committed = False

        def compensate(previous):
            """Restore the previous secret after an abandoned write."""
            if previous is None:
                self._keyring.delete_password(SERVICE_NAME, account)
            else:
                self._keyring.set_password(SERVICE_NAME, account, previous)

        def handle_timeout():
            """Mark the write as abandoned so a late completion can be undone."""
            nonlocal committed
            with state_lock:
                if committed:
                    return True
                abandoned.set()
                return False

        def write_and_verify():
            """Read back the new secret before treating the write as committed."""
            nonlocal committed
            previous = self._keyring.get_password(SERVICE_NAME, account)
            if abandoned.is_set():
                return
            write_completed = False
            try:
                self._keyring.set_password(SERVICE_NAME, account, value)
                write_completed = True
                if abandoned.is_set():
                    with state_lock:
                        must_compensate = not committed
                    if must_compensate:
                        compensate(previous)
                    return
                if self._keyring.get_password(SERVICE_NAME, account) != value:
                    raise CredentialStoreError("keyring write verification failed")
                with state_lock:
                    if abandoned.is_set():
                        must_compensate = True
                    else:
                        committed = True
                        must_compensate = False
                if must_compensate:
                    compensate(previous)
            except Exception:
                if write_completed:
                    should_restore = False
                    with state_lock:
                        should_restore = not committed
                        if should_restore:
                            abandoned.set()
                    if should_restore:
                        compensate(previous)
                raise

        try:
            self._run_keyring(
                write_and_verify,
                on_timeout=handle_timeout,
                preflight=("set", SERVICE_NAME, account),
            )
        except CredentialStoreError:
            raise
        except Exception as exc:  # keyring backends expose different exception types
            raise CredentialStoreError(
                f"OS credential store unavailable: {exc}"
            ) from exc

    def get_secret(self, namespace: str, identifier: str) -> str | None:
        """Load a secret, or return ``None`` when no entry exists."""
        try:
            account = self._username(namespace, identifier)
            return self._run_keyring(
                lambda: self._keyring.get_password(SERVICE_NAME, account),
                preflight=("get", SERVICE_NAME, account),
            )
        except Exception as exc:
            raise CredentialStoreError(
                f"OS credential store unavailable: {exc}"
            ) from exc

    def delete_secret(self, namespace: str, identifier: str) -> None:
        """Delete a secret when the backend supports deletion of an existing entry."""
        account = self._username(namespace, identifier)

        def delete_if_present():
            """Treat an already absent secret as a successful deletion."""
            if self._keyring.get_password(SERVICE_NAME, account) is not None:
                self._keyring.delete_password(SERVICE_NAME, account)

        try:
            self._run_keyring(
                delete_if_present,
                preflight=("delete", SERVICE_NAME, account),
            )
        except Exception as exc:
            raise CredentialStoreError(
                f"OS credential store unavailable: {exc}"
            ) from exc

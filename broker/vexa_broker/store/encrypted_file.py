"""`LocalEncryptedStore`, the usual place: AES-256-GCM, one random 96-bit nonce per version, the path
and version bound as associated data so a ciphertext cannot be replayed under another name. The rows
live in their own SQLite file beside the broker's metadata; the key comes from a file the deployment
supplies and never touches the state volume. Removed rows are overwritten on disk (``secure_delete``).
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Optional

from ..obs import log_event
from .port import KEEP_VERSIONS, Record, StoreUnavailable, check_path


def load_store_key(path: "str | Path") -> bytes:
    """The local store key: 64 hex characters (`openssl rand -hex 32`), whitespace stripped."""
    try:
        text = Path(path).read_text().strip()
        key = bytes.fromhex(text)
    except (OSError, ValueError):
        raise StoreUnavailable("config") from None
    if len(key) != 32:
        raise StoreUnavailable("config")
    return key


class LocalEncryptedStore:
    name = "local"

    def __init__(self, db_path: Path, key: bytes) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        if len(key) != 32:
            raise StoreUnavailable("config")
        self._aead = AESGCM(key)
        self._key_id = hashlib.sha256(b"vexa-credential-store-key-id\0" + key).hexdigest()[:16]
        self._db = Path(db_path)
        self._lock = threading.Lock()
        self._mixed_logged = False
        try:
            with closing(self._connect()) as c:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS secret_versions (path TEXT NOT NULL, version INTEGER NOT NULL,"
                    " nonce BLOB NOT NULL, ciphertext BLOB NOT NULL, key_id TEXT NOT NULL, created REAL NOT NULL,"
                    " PRIMARY KEY (path, version))"
                )
        except sqlite3.Error:
            raise StoreUnavailable("config") from None
        self._index()

    def _index(self) -> None:
        """the readiness check asks which keys the rows are under; this index answers it without reading the rows. A store
        that cannot take it now (read only, full, or held by another writer) opens without it and is read as before"""
        try:
            with closing(self._connect()) as c:
                c.execute("PRAGMA busy_timeout=1000")
                c.execute("CREATE INDEX IF NOT EXISTS secret_versions_key_id ON secret_versions(key_id)")
        except sqlite3.Error:
            log_event("broker_fault", level="warning", fields={"source": "store", "kind": "index_not_made"})

    def _connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self._db, timeout=10, isolation_level=None)
        c.execute("PRAGMA secure_delete=ON")   # a destroyed version is overwritten, not left in free pages
        return c

    @staticmethod
    def _aad(path: str, version: int) -> bytes:
        return f"credential-broker.v1\0{path}\0{version}".encode()

    def put(self, path: str, data: dict, *, cas: Optional[int] = None) -> Record:
        check_path(path)
        plaintext = json.dumps(data, separators=(",", ":")).encode()
        with self._lock:
            try:
                with closing(self._connect()) as c:
                    c.execute("BEGIN IMMEDIATE")
                    try:
                        current = c.execute(
                            "SELECT COALESCE(MAX(version), 0) FROM secret_versions WHERE path=?", (path,)
                        ).fetchone()[0]
                        if cas is not None and cas != current:
                            raise StoreUnavailable("conflict")
                        version = current + 1
                        nonce = os.urandom(12)
                        ciphertext = self._aead.encrypt(nonce, plaintext, self._aad(path, version))
                        c.execute(
                            "INSERT INTO secret_versions VALUES (?,?,?,?,?,?)",
                            (path, version, nonce, ciphertext, self._key_id, time.time()),
                        )
                        c.execute("DELETE FROM secret_versions WHERE path=? AND version<=?",
                                  (path, version - KEEP_VERSIONS))
                    except BaseException:
                        c.execute("ROLLBACK")
                        raise
                    c.execute("COMMIT")
            except sqlite3.Error:
                raise StoreUnavailable("transport") from None
        return Record(data=data, version=version, receipt=uuid.uuid4().hex)

    def get(self, path: str, *, version: Optional[int] = None) -> Optional[Record]:
        from cryptography.exceptions import InvalidTag

        check_path(path)
        try:
            with closing(self._connect()) as c:
                if version is None:
                    row = c.execute(
                        "SELECT version, nonce, ciphertext FROM secret_versions WHERE path=?"
                        " ORDER BY version DESC LIMIT 1",
                        (path,),
                    ).fetchone()
                else:
                    row = c.execute(
                        "SELECT version, nonce, ciphertext FROM secret_versions WHERE path=? AND version=?",
                        (path, int(version)),
                    ).fetchone()
        except sqlite3.Error:
            raise StoreUnavailable("transport") from None
        if row is None:
            return None
        stored_version, nonce, ciphertext = row
        try:
            plaintext = self._aead.decrypt(nonce, ciphertext, self._aad(path, stored_version))
        except InvalidTag:
            # A different key, or bytes changed on disk. Never "absent": that would let a
            # tampered row read as a revoked credential.
            raise StoreUnavailable("integrity") from None
        return Record(data=json.loads(plaintext), version=stored_version, receipt=uuid.uuid4().hex)

    def delete(self, path: str) -> None:
        """Destroy every version of ``path``. Deleting a path that holds nothing is not an error."""
        check_path(path)
        with self._lock:
            try:
                with closing(self._connect()) as c:
                    c.execute("DELETE FROM secret_versions WHERE path=?", (path,))
            except sqlite3.Error:
                raise StoreUnavailable("transport") from None

    def opens_what_it_holds(self) -> bool:
        """Whether every record here was written with this store's key; true for a store that holds none."""
        try:
            with closing(self._connect()) as c:
                return c.execute("SELECT 1 FROM secret_versions WHERE key_id<>? LIMIT 1", (self._key_id,)).fetchone() is None
        except sqlite3.Error:
            raise StoreUnavailable("transport") from None

    def count(self) -> tuple[int, int]:
        """How many records are here, and how many of them were last written with another key. Nothing is decrypted."""
        try:
            with closing(self._connect()) as c:
                return c.execute("SELECT COUNT(*), COALESCE(SUM(key_id<>?), 0) FROM secret_versions AS s WHERE version="
                                 "(SELECT MAX(version) FROM secret_versions WHERE path=s.path)", (self._key_id,)).fetchone()
        except sqlite3.Error:
            raise StoreUnavailable("transport") from None

    def paths(self, folder: str) -> list[str]:
        """Every path under ``folder``."""
        try:
            with closing(self._connect()) as c:
                held = c.execute("SELECT DISTINCT path FROM secret_versions").fetchall()
        except sqlite3.Error:
            raise StoreUnavailable("transport") from None
        return sorted(path for (path,) in held if path.startswith(folder + "/"))

    def healthy(self) -> bool:
        """True when the store is empty or holds a row written under this key. A store whose every
        row was written under another key was opened with the wrong key: ``integrity``, so the
        broker is not ready rather than failing each stored connection and writing new rows that
        the right key cannot read. Rows of another key beside rows of this one stay unreadable on
        their own paths and do not take the others down; the store stays ready and logs one
        ``integrity_mixed`` fault line per process, since either key may be the wrong one."""
        try:
            with closing(self._connect()) as c:
                ours = c.execute("SELECT 1 FROM secret_versions WHERE key_id=? LIMIT 1", (self._key_id,)).fetchone()
                other = c.execute("SELECT 1 FROM secret_versions WHERE key_id<>? LIMIT 1", (self._key_id,)).fetchone()
        except sqlite3.Error:
            return False
        if other is not None and ours is None:
            raise StoreUnavailable("integrity")
        if other is not None and not self._mixed_logged:
            self._mixed_logged = True
            log_event("broker_fault", level="warning", fields={"source": "store", "kind": "integrity_mixed"})
        return True

"""SQLite configuration, bootstrap and administrator sessions."""
from contextlib import contextmanager
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
import time
import uuid

from .config import Settings

SESSION_AGE = 12 * 3600


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password, salt=None):
    salt = salt if salt is not None else secrets.token_bytes(16)
    value = hashlib.scrypt(password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=160 * 1024**2)
    return f"{salt.hex()}:{value.hex()}"


class Store:
    def __init__(self, data):
        self.directory = Path(data)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.database = self.directory / "pistream.sqlite3"
        self.pairing_file = self.directory / "setup-code"
        self.database.touch(mode=0o600, exist_ok=True)
        self.database.chmod(0o600)
        self.dummy_password = hash_password(secrets.token_hex())
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK (id=1), body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS identity (id INTEGER PRIMARY KEY CHECK (id=1), uuid TEXT NOT NULL,
                    username TEXT, password TEXT);
                CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS discovery (scope TEXT PRIMARY KEY, body TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO settings VALUES (1, ?)", (Settings().model_dump_json(),))
            db.execute("INSERT OR IGNORE INTO identity (id, uuid) VALUES (1, ?)", (str(uuid.uuid4()),))
        if not self.identity()["username"]:
            self.generate_pairing_code()

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.database, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def generate_pairing_code(self):
        try:
            descriptor = os.open(self.pairing_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return
        with os.fdopen(descriptor, "w") as file:
            file.write(secrets.token_urlsafe(18) + "\n")

    def identity(self):
        with self.db() as db:
            row = db.execute("SELECT uuid, username FROM identity WHERE id=1").fetchone()
            return dict(row)

    def config(self):
        with self.db() as db:
            return Settings.model_validate_json(db.execute("SELECT body FROM settings WHERE id=1").fetchone()[0])

    def update_config(self, update, *, replace=False):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            base = {} if replace else Settings.model_validate_json(db.execute("SELECT body FROM settings WHERE id=1").fetchone()[0]).model_dump()
            config = Settings.model_validate({**base, **update})
            db.execute("UPDATE settings SET body=? WHERE id=1", (config.model_dump_json(),))
        return config

    def bootstrap(self, code, username, password):
        try:
            expected = self.pairing_file.read_text().strip()
        except FileNotFoundError:
            return False
        if not hmac.compare_digest(code.encode(), expected.encode()):
            return False
        encoded = hash_password(password)
        with self.db() as db:
            result = db.execute("UPDATE identity SET username=?, password=? WHERE id=1 AND username IS NULL", (username, encoded))
            if result.rowcount != 1:
                return False
        self.pairing_file.unlink(missing_ok=True)
        return True

    def verify(self, username, password):
        with self.db() as db:
            row = db.execute("SELECT username, password FROM identity WHERE id=1").fetchone()
        encoded = row["password"] or self.dummy_password
        candidate = hash_password(password, bytes.fromhex(encoded.split(":")[0]))
        return hmac.compare_digest(candidate, encoded) and username == row["username"]

    def change_password(self, password):
        encoded = hash_password(password)
        with self.db() as db:
            db.execute("UPDATE identity SET password=? WHERE id=1", (encoded,))
            db.execute("DELETE FROM sessions")

    def create_session(self):
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?)", (digest(token), now + SESSION_AGE))
        return token

    def session_valid(self, token):
        if not token or len(token) != 43:
            return False
        with self.db() as db:
            return db.execute("SELECT EXISTS(SELECT 1 FROM sessions WHERE token=? AND expires>?)",
                              (digest(token), time.time())).fetchone()[0] == 1

    def revoke(self, token):
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE token=?", (digest(token or ""),))

    def reset(self):
        self.pairing_file.unlink(missing_ok=True)
        self.generate_pairing_code()
        with self.db() as db:
            db.execute("UPDATE identity SET username=NULL, password=NULL WHERE id=1")
            db.execute("UPDATE settings SET body=? WHERE id=1", (Settings().model_dump_json(),))
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM discovery")

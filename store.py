"""SQLite store for sessions and course work. Material and billing tables have separate owners."""

import contextlib
import hashlib
import os
import secrets
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def data_dir():
    return Path(os.getenv("ZHIDA_DATA_DIR", ROOT / "data")).resolve()


def connect():
    folder = data_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(folder / "app.sqlite3", timeout=45)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=45000")
    return conn


@contextlib.contextmanager
def database():
    conn = connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init(conn):
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS schema_history(v INTEGER PRIMARY KEY, applied TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
      salt BLOB NOT NULL, password_hash BLOB NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS login_limits(bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, until INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS scope(uid INTEGER REFERENCES users, chapter TEXT, level TEXT NOT NULL, PRIMARY KEY(uid,chapter));
    CREATE TABLE IF NOT EXISTS threads(id INTEGER PRIMARY KEY, uid INTEGER REFERENCES users, title TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, tid INTEGER REFERENCES threads ON DELETE CASCADE, role TEXT, text TEXT,
      evidence TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS message_thread ON messages(tid,id);
    CREATE TABLE IF NOT EXISTS exercises(id INTEGER PRIMARY KEY, uid INTEGER REFERENCES users, payload TEXT, chapter_id TEXT,
      wrong INTEGER NOT NULL DEFAULT 0, attempted INTEGER NOT NULL DEFAULT 0, response TEXT DEFAULT '', grade TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS exercise_revisions(exercise_id INTEGER PRIMARY KEY REFERENCES exercises(id),
      previous_payload TEXT NOT NULL, previous_attempted INTEGER NOT NULL, previous_response TEXT, previous_grade TEXT,
      repaired_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, uid INTEGER REFERENCES users, title TEXT NOT NULL,
      parent_id INTEGER REFERENCES notes ON DELETE SET NULL, chapter_id TEXT, tags TEXT NOT NULL DEFAULT '[]',
      favorite INTEGER NOT NULL DEFAULT 0, blocks TEXT NOT NULL DEFAULT '[]', source TEXT,
      updated_at TEXT DEFAULT CURRENT_TIMESTAMP, revision INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, uid INTEGER REFERENCES users, title TEXT NOT NULL,
      chapter_id TEXT, done INTEGER NOT NULL DEFAULT 0);
    INSERT OR IGNORE INTO schema_history(v) VALUES (1), (3);
    """)
    conn.execute("BEGIN IMMEDIATE")
    if not any(
        column[1] == "examples"
        for column in conn.execute("PRAGMA table_info(messages)")
    ):
        conn.execute(
            "ALTER TABLE messages ADD COLUMN examples TEXT NOT NULL DEFAULT '[]'"
        )
    conn.execute("INSERT OR IGNORE INTO schema_history(v) VALUES (4)")
    conn.commit()


def salt_and_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024
    )
    return salt, digest


def token_digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()

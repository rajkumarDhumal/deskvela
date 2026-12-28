import shutil
import sqlite3

import pytest

from app.db import Database
from app.db.database import MIGRATIONS_DIR

INSERT = (
    "INSERT INTO conversations (id, title, created_at, updated_at) "
    "VALUES ('c1', 'Hello', 'now', 'now')"
)


def test_data_survives_reopening(tmp_path):
    db = Database(tmp_path / "a.db")
    with db.transaction() as conn:
        conn.execute(INSERT)
    db.close()
    reopened = Database(tmp_path / "a.db")
    assert reopened.query("SELECT title FROM conversations")[0]["title"] == "Hello"
    reopened.close()


def test_failed_transaction_rolls_back(tmp_path):
    db = Database(tmp_path / "a.db")
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(INSERT)
        conn.execute(INSERT)
    assert db.query("SELECT * FROM conversations") == []
    db.close()


def test_upgrade_backs_up_and_a_bad_migration_changes_nothing(tmp_path):
    migrations = tmp_path / "m"
    migrations.mkdir()
    (migrations / "0001_a.sql").write_text("CREATE TABLE a (x);")
    path = tmp_path / "a.db"
    Database(path, migrations).close()

    second = migrations / "0002_b.sql"
    second.write_text("CREATE TABLE b (x);\nINSERT INTO missing VALUES (1);")
    with pytest.raises(sqlite3.OperationalError):
        Database(path, migrations)
    assert (tmp_path / "a.v1.backup.db").exists()

    second.write_text("CREATE TABLE b (x);")  # would fail if table b had been left behind
    db = Database(path, migrations)
    assert db.version == 2
    db.close()


def test_newer_database_is_refused(tmp_path):
    path = tmp_path / "a.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 999")
    conn.close()
    with pytest.raises(RuntimeError, match="999"):
        Database(path)


def test_existing_chats_count_as_never_sent(tmp_path):
    """Upgrading a real version 1 database, as written by the first release."""
    old = tmp_path / "m"
    old.mkdir()
    shutil.copy(MIGRATIONS_DIR / "0001_conversations.sql", old)
    db = Database(tmp_path / "a.db", old)
    with db.transaction() as conn:
        conn.execute(INSERT)
        conn.execute(
            "INSERT INTO messages VALUES ('m1', 'c1', 1, 'user', 'Hi', 'complete', NULL, 'now')"
        )
    db.close()
    db = Database(tmp_path / "a.db")
    row = db.query("SELECT content, sent_to_cloud FROM messages")[0]
    assert tuple(row) == ("Hi", 0)
    db.close()

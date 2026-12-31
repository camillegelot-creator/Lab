import json
import sqlite3

import pytest

from scripts.backup import create_backup, restore_backup


def test_backup_and_restore(tmp_path):
    database = tmp_path / "source.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)")
        connection.execute("INSERT INTO users (email) VALUES ('admin@example.org')")
        connection.execute("CREATE TABLE catalog_entries (id TEXT PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO catalog_entries (id, name) VALUES ('1', 'Product')")
        connection.execute("CREATE TABLE suggestions (id INTEGER PRIMARY KEY, content TEXT)")
        connection.execute("INSERT INTO suggestions (content) VALUES ('Improve search')")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "file.txt").write_text("content", encoding="utf-8")

    target, archive = create_backup(database, uploads, tmp_path / "backups")
    assert archive.is_file()
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["table_rows"]["users"] == 1
    assert manifest["table_rows"]["catalog_entries"] == 1
    assert manifest["table_rows"]["suggestions"] == 1
    assert (target / "catalog_entries.csv").is_file()
    assert (target / "restricted" / "suggestions.csv").is_file()

    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM catalog_entries")
    (uploads / "file.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError):
        restore_backup(target, database, uploads, confirmed=False)
    restore_backup(target, database, uploads, confirmed=True)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM suggestions").fetchone()[0] == 1
    assert (uploads / "file.txt").read_text(encoding="utf-8") == "content"


def test_restore_revokes_restored_api_tokens(tmp_path):
    database = tmp_path / "source.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        connection.execute("CREATE TABLE api_tokens (id INTEGER PRIMARY KEY, revoked_at TEXT)")
        connection.execute("INSERT INTO api_tokens VALUES (1, NULL)")
        connection.execute("INSERT INTO api_tokens VALUES (2, '2026-01-01 00:00:00')")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    target, _ = create_backup(database, uploads, tmp_path / "backups")

    restored = tmp_path / "restored.db"
    restore_backup(target, restored, tmp_path / "restored-uploads", confirmed=True)
    with sqlite3.connect(restored) as connection:
        rows = connection.execute("SELECT id, revoked_at FROM api_tokens ORDER BY id").fetchall()
    assert rows[0][0] == 1 and rows[0][1] is not None
    assert rows[1] == (2, "2026-01-01 00:00:00")


def test_restore_rejects_modified_backup(tmp_path):
    database = tmp_path / "source.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    target, _ = create_backup(database, uploads, tmp_path / "backups")
    (target / "lab.db").write_bytes(b"modified")
    with pytest.raises(ValueError, match="Empreinte invalide"):
        restore_backup(target, tmp_path / "restored.db", tmp_path / "restored", confirmed=True)

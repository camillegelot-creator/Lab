import argparse
import csv
import hashlib
import json
import os
import shutil
import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import Path

COMMON_TABLES = ("catalog_entries", "physical_units", "storage_locations", "protocols")
RESTRICTED_TABLES = (
    "orders",
    "order_lines",
    "order_admin_info",
    "grant_accounts",
    "audit_events",
    "import_batches",
    "import_rows",
    "suggestions",
    "api_tokens",
    "api_idempotency_keys",
)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def export_table(connection, table, destination):
    cursor = connection.execute(f'SELECT * FROM "{table}"')
    names = [description[0] for description in cursor.description]
    rows = cursor.fetchall()
    with destination.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(names)
        writer.writerows(rows)
    return len(rows)


def create_backup(database, uploads, output):
    database = Path(database).resolve()
    uploads = Path(uploads).resolve()
    output = Path(output).resolve()
    if not database.is_file():
        raise FileNotFoundError(f"Base SQLite introuvable : {database}")
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = output / f"lab-backup-{timestamp}"
    target.mkdir(parents=True, exist_ok=False)
    restricted = target / "restricted"
    restricted.mkdir()
    os.chmod(restricted, 0o700)
    backup_database = target / "lab.db"
    with sqlite3.connect(database) as source, sqlite3.connect(backup_database) as destination:
        source.backup(destination)
    counts = {}
    with sqlite3.connect(backup_database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        for table in sorted(COMMON_TABLES):
            if table in tables:
                counts[table] = export_table(connection, table, target / f"{table}.csv")
        for table in sorted(RESTRICTED_TABLES):
            if table in tables:
                counts[table] = export_table(connection, table, restricted / f"{table}.csv")
        counts["users"] = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if uploads.is_dir():
        shutil.copytree(uploads, target / "uploads")
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "table_rows": counts,
        "files": {},
    }
    for path in sorted(target.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            manifest["files"][str(path.relative_to(target))] = sha256(path)
    manifest_path = target / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    archive = output / f"{target.name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as handle:
        for path in sorted(target.rglob("*")):
            if path.is_file():
                handle.write(path, path.relative_to(target.parent))
    return target, archive


def restore_backup(backup, database, uploads, confirmed=False):
    if not confirmed:
        raise ValueError("La restauration exige le paramètre explicite --yes.")
    backup = Path(backup).resolve()
    database = Path(database).resolve()
    uploads = Path(uploads).resolve()
    backup_database = backup / "lab.db"
    if not backup_database.is_file():
        raise FileNotFoundError(f"Sauvegarde invalide : {backup_database}")
    manifest_path = backup / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for relative, expected in manifest.get("files", {}).items():
            path = backup / relative
            if not path.is_file() or sha256(path) != expected:
                raise ValueError(f"Empreinte invalide pour {relative}")
    database.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_database, database)
    if uploads.exists():
        shutil.rmtree(uploads)
    if (backup / "uploads").is_dir():
        shutil.copytree(backup / "uploads", uploads)
    else:
        uploads.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='api_tokens'"
            )
        }
        if tables:
            connection.execute(
                "UPDATE api_tokens SET revoked_at = ? WHERE revoked_at IS NULL",
                (datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" "),),
            )
    return database


def main():
    parser = argparse.ArgumentParser(description="Sauvegarde ou restauration de Lab")
    subparsers = parser.add_subparsers(dest="command", required=True)
    backup_parser = subparsers.add_parser("create")
    backup_parser.add_argument(
        "--database", default=os.environ.get("LAB_SQLITE_PATH", "instance/lab.db")
    )
    backup_parser.add_argument(
        "--uploads", default=os.environ.get("LAB_UPLOAD_FOLDER", "instance/uploads")
    )
    backup_parser.add_argument("--output", default="backups")
    restore_parser = subparsers.add_parser("restore")
    restore_parser.add_argument("--backup", required=True)
    restore_parser.add_argument("--database", required=True)
    restore_parser.add_argument("--uploads", required=True)
    restore_parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    if args.command == "create":
        target, archive = create_backup(args.database, args.uploads, args.output)
        print(target)
        print(archive)
    else:
        print(restore_backup(args.backup, args.database, args.uploads, args.yes))


if __name__ == "__main__":
    main()

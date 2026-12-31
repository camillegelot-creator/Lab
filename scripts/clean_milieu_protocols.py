"""Supprime les protocoles « Milieu — … » créés par l'ancien import des feuilles Media."""

import argparse
import sqlite3
from pathlib import Path


def collect_milieu_protocols(connection):
    query = "SELECT id, title FROM protocols WHERE title LIKE ? OR title LIKE ?"
    return connection.execute(query, ("Milieu —%", "Milieu -%")).fetchall()


def main():
    parser = argparse.ArgumentParser(
        description="Supprime les protocoles « Milieu — » et leurs liens vers les fiches."
    )
    parser.add_argument("database", nargs="?", default="instance/lab.db")
    parser.add_argument("--dry-run", action="store_true", help="afficher sans supprimer")
    args = parser.parse_args()
    database = Path(args.database)
    if not database.exists():
        raise SystemExit("Base de données introuvable : " + str(database))
    connection = sqlite3.connect(database)
    rows = collect_milieu_protocols(connection)
    if not rows:
        print("Aucun protocole « Milieu — » trouvé.")
        return
    for protocol_id, title in rows:
        print(title)
    if args.dry_run:
        print("Essai à blanc : rien n'a été supprimé.")
        return
    with connection:
        for protocol_id, title in rows:
            links = connection.execute(
                "SELECT COUNT(*) FROM protocol_entries WHERE protocol_id = ?", (protocol_id,)
            ).fetchone()[0]
            connection.execute("DELETE FROM protocol_entries WHERE protocol_id = ?", (protocol_id,))
            connection.execute("DELETE FROM protocols WHERE id = ?", (protocol_id,))
            print("Supprimé : " + title + " (" + str(links) + " lien(s))")
    print(str(len(rows)) + " protocole(s) supprimé(s).")


if __name__ == "__main__":
    main()

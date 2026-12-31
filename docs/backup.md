# Sauvegarde et restauration

## Sauvegarde mensuelle

Depuis la racine du projet, avec l’environnement Python du projet :

```bash
python scripts/backup.py create \
  --database /chemin/vers/lab.db \
  --uploads /chemin/vers/uploads \
  --output /chemin/vers/backups
```

Dans le déploiement Docker fourni, les chemins sont `/data/lab.db` et `/data/uploads`. Le volume `lab_data` doit être inclus dans la sauvegarde de l’hôte.

La commande crée un dossier horodaté et une archive ZIP contenant :

- une copie SQLite cohérente de la base ;
- les fichiers téléversés ;
- les exports CSV communs ;
- un sous-dossier `restricted` pour les commandes, grants, imports, événements d’audit, jetons API et clés d’idempotence ;
- un manifeste avec les nombres de lignes et les empreintes SHA-256.

Conserver les archives sur un second stockage validé par le CEA, séparé du serveur applicatif. Les archives contiennent des données sensibles et des hachés de jetons : appliquer les mêmes restrictions d’accès qu’à la base. Le dossier `restricted` est créé en mode `0700`.

## Restauration

La restauration remplace la base et le dossier d’uploads actuels. Elle exige le paramètre `--yes` :

```bash
python scripts/backup.py restore \
  --backup /chemin/vers/backups/lab-backup-AAAAMMJJTHHMMSSZ \
  --database /chemin/vers/lab.db \
  --uploads /chemin/vers/uploads \
  --yes
```

Le manifeste est vérifié avant toute copie. Faire d’abord une restauration d’essai dans un répertoire temporaire et contrôler le nombre de fiches, tubes, commandes et utilisateurs.

**Sécurité après restauration :**

1. tous les jetons API restaurés sont révoqués automatiquement, y compris ceux qui étaient actifs dans la sauvegarde ;
2. créer de nouveaux jetons personnels pour les personnes concernées ;
3. faire une rotation de `SECRET_KEY` pour invalider les sessions web existantes ;
4. vérifier les comptes et rôles avant de rouvrir l’accès.

## Automatisation

Une tâche planifiée de l’hôte peut appeler la commande `create` chaque nuit après validation CEA. Aucun schedule n’est créé par le dépôt. L’export manuel mensuel reste utile comme copie indépendante. Conserver par exemple 30 sauvegardes quotidiennes et 12 sauvegardes mensuelles, selon la politique validée par le CEA, et tester périodiquement une restauration.

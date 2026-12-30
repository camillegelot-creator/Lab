# Lab

Application web interne pour centraliser les données structurées d’un laboratoire de biologie. Elle est destinée à Camille, Alice et Niccolo, avec des comptes individuels et des droits adaptés.

## Objectif

Offrir une recherche et des fiches communes pour les produits, anticorps, plasmides et lignées cellulaires, avec leurs commandes, protocoles et emplacements. **Benchling reste la référence pour les séquences** et **TalkSpirit reste l’outil de suivi de projet**.

## Fonctionnalités

- catalogue des produits, anticorps, plasmides et lignées, avec recherche élargie aux références et identifiants historiques ou de banque ;
- tags libres par fiche, avec auteur, initiales, couleur accessible, recherche et filtre « Mes tags uniquement » ;
- tubes, fioles, stocks et positions hiérarchiques, dont les boîtes 9 × 9 à −80 °C, avec quantité à zéro et suppression d’une unité sans supprimer la fiche ;
- commandes filtrées sur les lignes CG/Cam/Camille/CamilleGelot et classées en frais de mission, fonctionnement ou prestations ;
- liste partagée de suggestions d’amélioration pour toute l’équipe ;
- facturation et livraison dans un espace administrateur séparé ;
- comptes et grants avec éligibilité, restrictions et solde **estimé** ;
- protocoles versionnés et reliés aux fiches ;
- imports Excel avec prévisualisation, revue manuelle des lignes douteuses, prévention des doublons et audit ;
- API agent avec jetons personnels, prévalidation et idempotence ;
- interface **française / english**, français par défaut ;
- exports CSV et sauvegardes SQLite avec manifeste SHA-256.

Les emplacements structurés des produits, anticorps et plasmides sont différés jusqu’au déménagement. Les équipements/garanties, la comptabilité officielle et le suivi de projet ne sont pas dans le périmètre initial.

## Langues

Le bouton **FR / EN** est présent sur toutes les pages, y compris la connexion. Le choix est mémorisé dans le cookie `lab_locale` pendant un an. L’agent répond dans la langue de l’utilisateur et les erreurs API honorent `Accept-Language`.

Seuls les textes de l’interface sont traduits. Les noms de produits, références, notes et contenus de protocoles ne sont jamais traduits automatiquement. Les valeurs techniques enregistrées (`cell_line`, `needs_review`, etc.) ne changent pas.

## Démarrage local

Prérequis : Python 3.12.

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export DATABASE_URL="sqlite:///$PWD/instance/lab.db"
export UPLOAD_FOLDER="$PWD/instance/uploads"
flask --app app db upgrade
flask --app app create-user \
  --email admin@example.org \
  --name "Admin" \
  --role admin
flask --app app run --host 127.0.0.1 --port 8000
```

Le mot de passe est demandé sans être affiché et doit contenir au moins 12 caractères. Ouvrir ensuite `http://127.0.0.1:8000`. Créer ensuite un compte nominatif pour chaque personne ; ne jamais partager le compte administrateur.

## Docker

```bash
cp .env.example .env
# Remplacer SECRET_KEY dans .env avant le démarrage.
docker compose up --build -d
docker compose exec web flask --app app create-user \
  --email admin@example.org \
  --name "Admin" \
  --role admin
```

Le point d’entrée applique les migrations avant de lancer Gunicorn. Compose publie uniquement `127.0.0.1:8000:8000`. Ne pas ajouter de tunnel, d’ingress public ou de publication `0.0.0.0` côté hôte. Pour un accès CEA ultérieur, faire valider un reverse proxy interne et passer `SESSION_COOKIE_SECURE=true` derrière HTTPS.

## Imports Excel

Les fichiers sources réels ne sont jamais commités. Ordre conseillé :

1. `Produits_CG.xlsx` ;
2. `Antibodies_CG_updated.xlsx` ;
3. `Bank plasmids 26.12.02.xlsx` ;
4. `Cell lines 26.12.02.xlsx` ;
5. commandes annuelles CG, puis informations administratives par un administrateur.

Chaque import suit : lecture → classement → prévisualisation → revue des lignes à vérifier → approbation explicite → transaction → audit. Les cellules vides n’effacent pas les valeurs existantes. Une ligne en attente bloque la confirmation ; un doublon possible exige de lier explicitement une fiche existante ou de confirmer une fiche distincte. Les conflits non résolus ne sont pas écrits.

Le profil `catalog_corrections` utilise la feuille `À réimporter` pour modifier uniquement des fiches existantes par UUID Lab, sans création, scission ou changement de cible. Les feuilles `À vérifier manuellement` et `Journal` sont ignorées par l’import. Les effacements exigent les colonnes explicites `clear_fields` ou `clear_attributes`. Les liens Benchling sont réservés aux plasmides.

Voir [docs/imports.md](docs/imports.md) pour les formats et les règles de rapprochement.

## Unités physiques

Sur une unité existante, les éditeurs et administrateurs peuvent mettre la quantité à `0` pour vider le stock sans supprimer la ligne ni la fiche. La création d’une unité exige toujours une quantité d’au moins `1`.

Le bouton **Supprimer** retire uniquement l’unité physique choisie, après confirmation, depuis la fiche, la liste des unités ou le formulaire de modification. La fiche catalogue, ses commandes et ses tags sont conservés. La suppression est journalisée dans l’audit avec l’unité, sa quantité et sa fiche parente ; les viewers restent en lecture seule.

## Tags

Chaque fiche peut porter plusieurs tags libres, par exemple « Manip PCR ». Tous les utilisateurs les voient sur la fiche et dans les résultats, avec la couleur et les initiales de leur auteur. Chacun gère uniquement ses propres tags : les viewers peuvent ainsi taguer sans obtenir le droit de modifier les autres champs du catalogue, et un administrateur ne peut pas modifier les tags des autres.

Seuls les espaces aux extrémités du texte sont retirés, avec une limite de 120 caractères. Un même auteur ne peut pas répéter exactement le même tag sur une fiche ; les autres auteurs et les autres fiches peuvent réutiliser ce texte. La couleur se choisit dans une palette fixe à contraste accessible, avec une couleur par défaut stable propre à chaque utilisateur.

La recherche inclut les tags. Un clic sur un badge applique un filtre de texte exact, et « Mes tags uniquement » se combine avec ce filtre, la recherche et le Type. Les formulaires d’ajout, de modification, de suppression et de filtrage fonctionnent sans JavaScript ; l’autocomplétion propose uniquement les tags de l’utilisateur connecté.

Les tags ne sont ni nettoyés, ni fusionnés, ni ajoutés au référentiel des catégories. Un administrateur peut réutiliser manuellement leur texte dans le champ Catégorie si un usage devient collectif. Ils restent attachés à la fiche lors d’un changement de Type et ne modifient pas sa Catégorie.

## Comptes API et agent

Chaque utilisateur crée et révoque ses jetons dans **Mes jetons API**. Seul le haché du jeton est stocké ; le secret est affiché une seule fois. Un jeton expiré, révoqué ou appartenant à un compte désactivé est refusé.

La Phase A contient uniquement le code, l’API et les tests synthétiques de `lab-data-steward`. **Aucun agent, connecteur, credential ou déploiement Studio n’est créé par ce dépôt.** La Phase B reste soumise aux prérequis CEA/DSI décrits dans [docs/agent.md](docs/agent.md).

## Vérifications

```bash
pip install -r requirements-dev.txt
ruff format --check agent app scripts tests
ruff check agent app scripts tests
pytest
agents info .
```

Pour vérifier les migrations sur une base jetable :

```bash
export SECRET_KEY=test-only
export DATABASE_URL="sqlite:////tmp/lab-check.db"
flask --app app db upgrade
flask --app app db check
```

Le workflow [CI](.github/workflows/ci.yml) exécute ces vérifications sur chaque PR et sur `main`, avec en plus le chargement de la définition de l’agent.

Les tests utilisent uniquement des classeurs et données synthétiques. Deux avertissements de dépréciation peuvent venir de `temporalio`/OpenTelemetry avec le SDK agent ; ils ne proviennent pas du code applicatif.

## Sauvegarde mensuelle

```bash
python scripts/backup.py create \
  --database instance/lab.db \
  --uploads instance/uploads \
  --output /chemin/vers/backups
```

Conserver les archives sur un second stockage validé par le CEA. Elles contiennent des données sensibles, des hachés de jetons et des rapports d’import. Après une restauration, **tous les jetons API restaurés sont révoqués automatiquement** ; il faut en créer de nouveaux et faire une rotation de `SECRET_KEY` pour invalider les sessions web.

Voir [docs/backup.md](docs/backup.md) pour la restauration et les contrôles.

## Personnalisation

- templates : `app/templates/` ;
- style : `app/static/style.css` ;
- traductions : `app/translations_en.py` ;
- métier et imports : `app/` hors templates ;
- agent et permissions : `agent/`.

Une évolution visuelle ne devrait donc pas réécrire les imports. Toute nouvelle chaîne française visible doit avoir sa traduction anglaise dans `app/translations_en.py` ; les tests d’audit la signaleront.

## Documentation

- [Architecture](docs/architecture.md)
- [Imports](docs/imports.md)
- [Agent et Phase B](docs/agent.md)
- [Sauvegardes](docs/backup.md)
- [Contribution](CONTRIBUTING.md)

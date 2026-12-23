# Imports Excel et agent

## Principe

Les classeurs sources ne sont pas commités dans Git. Ils sont téléversés dans le dossier d’uploads de l’instance, analysés, puis conservés avec le rapport d’import.

Chaque ligne de prévisualisation porte :

- le profil et la ligne source ;
- une clé stable lorsque le format en fournit une ;
- l’action proposée : `create`, `update` ou `conflict` ;
- les données normalisées et les avertissements.

Dans l’interface web, seul un administrateur confirme un import Excel. Dans l’API agent, un éditeur peut confirmer ses propres lots non sensibles après approbation explicite ; un administrateur peut traiter tous les lots.

Les lignes en conflit ne sont pas écrites. Une erreur pendant la confirmation annule toute la transaction. Tous les doublons de `source_key` dans un même lot passent en conflit, et un enfant dont le parent est en conflit est également bloqué.

## Profils Excel

| Profil | Source attendue | Traitement particulier |
|---|---|---|
| `products_cg` | Feuille `Produits CG` | Catégories, fournisseurs, références et commandes source |
| `antibodies` | Feuille `Antibodies` | Tableaux principal et latéral, références brutes conservées |
| `plasmids` | Feuille `Feuil1` | Numéro de banque stable, Benchling et prestataire de séquençage à compléter |
| `cell_lines` | Feuilles `Cell lines`, `-80°C`, `Media` | Grilles 9 × 9, positions A–J sans I, protocoles de milieu |
| `orders_cg` | Feuilles `2023` à `2026` | Uniquement CG/Cam/Camille/CamilleGelot, produits multilignes éclatés |
| `order_admin` | Feuille `Feuille 1` | Mêmes alias CG et informations administratives restreintes |

Les lignes Alice, Niccolo, CC ou toute autre personne sont exclues des imports de commandes. Les feuilles 2009–2022 et `2025 (Archive)` ne sont pas empilées automatiquement avec les années actives.

## Lignées et boîtes

Les valeurs numériques des grilles sont reliées à l’identifiant historique de la lignée. Les libellés texte deviennent des unités `needs_review` plutôt que d’être rattachés au hasard.

Les quantités des listes latérales sont comparées aux cases occupées. Les écarts produisent des avertissements et, lorsque la liste déclare davantage de tubes, des unités `needs_review` sans position. Ces avertissements sont conservés pour arbitrage ; ils ne relancent pas une campagne de vérification physique des données déjà validées.

## Mises à jour ultérieures

Les cellules vides ne remplacent pas les valeurs existantes lors d’une mise à jour importée. Les relations ne sont pas effacées si leurs clés parentes sont absentes. Les valeurs non vides sont appliquées après validation.

Les clés stables sont privilégiées. Un rapprochement par nom n’est utilisé que pour le catalogue et signale les correspondances multiples. Pour les commandes, l’année, le code labo, le numéro et le fournisseur participent à la clé.

## Profil API `agent`

Le profil `agent` n’accepte pas de classeur et n’est pas sélectionnable dans l’interface Excel. Il accepte 1 à 100 éléments JSON de types :

- `catalog_entry` ;
- `storage_location` ;
- `physical_unit`, uniquement pour les lignées cellulaires ;
- `protocol`, avec numéro de version calculé par le serveur.

Sont refusés : cibles `order` ou `grant`, attributs `source_orders`, `last_order`, `sequencing_*`, champs inconnus et liens ambigus. Un protocole agent crée une nouvelle version au lieu d’écraser l’historique. Si une version concurrente apparaît entre prévisualisation et confirmation, le lot échoue sans écriture et une nouvelle prévisualisation est requise.

La confirmation API exige le digest exact de la prévisualisation. Si des conflits sont présents, `allow_conflicts: true` doit avoir été explicitement approuvé par la personne.

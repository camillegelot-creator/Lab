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
| `catalog_corrections` | Feuille `À réimporter` | Corrections ciblées par UUID Lab, sans création ni changement de cible |
| `orders_cg` | Feuilles `2023` à `2026` | Uniquement CG/Cam/Camille/CamilleGelot, produits multilignes éclatés |
| `order_admin` | Feuille `Feuille 1` | Mêmes alias CG et informations administratives restreintes |

Les lignes Alice, Niccolo, CC ou toute autre personne sont exclues des imports de commandes. Les feuilles 2009–2022 et `2025 (Archive)` ne sont pas empilées automatiquement avec les années actives.

## Corrections du catalogue par UUID

Le profil `catalog_corrections` lit uniquement la feuille `À réimporter`. Les feuilles `À vérifier manuellement` et `Journal` peuvent donc accompagner le classeur sans être importées. Les colonnes `id`, `entry_type` et `name` sont obligatoires. Les autres colonnes métier acceptées sont `aliases`, `category`, `supplier`, `supplier_ref`, `manufacturer`, `manufacturer_ref`, `catalog_url`, `benchling_url`, `legacy_location`, `notes` et `attributes_json`.

Chaque `id` doit être l’UUID d’une fiche existante et le type doit correspondre. Un UUID inconnu, absent, dupliqué dans le lot ou associé à un autre type passe en conflit : le profil ne crée jamais de fiche et ne recherche pas de cible par le nom. La `source_key` existante est conservée. La scission, la création d’une fiche distincte et la liaison vers un autre UUID sont désactivées.

Les cellules vides ne modifient rien. Pour effacer explicitement une valeur, il faut la nommer dans `clear_fields` ou `clear_attributes`, sans remplir simultanément sa colonne de remplacement. Les attributs modifiés sont fournis dans `attributes_json`, sous forme d’objet JSON. La prévisualisation présente la fiche complète après fusion ; la confirmation revérifie la cible, son type, sa `source_key` et les doublons apparus après la prévisualisation. Toute erreur annule la transaction.

Un lien `benchling_url` est accepté uniquement pour les plasmides, dans les formulaires, les imports Excel et l’API agent.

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

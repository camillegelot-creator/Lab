# Architecture

## 1. Limites fonctionnelles

Lab gère les données structurées du laboratoire. Il ne remplace ni Benchling pour les séquences, ni TalkSpirit pour le suivi de projet, ni les outils comptables du CEA pour les soldes officiels.

Le socle couvre les produits, anticorps, plasmides, lignées cellulaires, tubes et emplacements, commandes CG, informations administratives restreintes, protocoles versionnés et comptes/grants. Les emplacements structurés hors lignées sont différés jusqu’au déménagement. Les équipements et garanties restent hors périmètre.

## 2. Modèle de données

- **User** : compte nominatif et rôle `admin`, `editor` ou `viewer` ;
- **CatalogEntry** : produit, anticorps, plasmide ou lignée ;
- **CatalogTag** : tag libre rattaché à une fiche, avec auteur, texte et couleur ;
- **PhysicalUnit** : tube, fiole ou stock physique rattaché à une entrée ;
- **StorageLocation** : pièce, congélateur, rack, boîte et position ;
- **Order / OrderLine** : historique et liens catalogue ;
- **OrderAdminInfo** : facturation/livraison dans un espace administrateur ;
- **Protocol** : contenu versionné relié à zéro ou plusieurs entrées ;
- **GrantAccount** : éligibilité, restrictions, budget et solde estimé ;
- **ImportBatch / ImportRow** : source, prévisualisation, validation et résultat ;
- **AuditEvent** : auteur, date, action et détails ;
- **ApiToken** : propriétaire, nom, préfixe, haché, expiration et révocation ;
- **ApiIdempotencyKey** : portée utilisateur/opération, hash de requête et réponse à rejouer.

Chaque fiche possède un identifiant interne stable. `CMD001` seul n’identifie jamais une commande, car les codes recommencent chaque année. Les références fournisseurs sont du texte.

Les catégories restent en texte libre pendant la phase d’observation. Le formulaire propose les libellés déjà utilisés sans imposer de choix et signale les variantes sans bloquer l’enregistrement. La page administrateur `/admin/categories` présente un inventaire en lecture seule des variantes, de leurs volumes et des fiches sans catégorie. Lorsqu’un administrateur aura validé un référentiel stable, une évolution séparée pourra remplacer la saisie libre par une liste contrôlée, après prévisualisation des correspondances.

Les tags sont indépendants des catégories. Chaque `CatalogTag` appartient à une fiche et à un auteur ; une contrainte d’unicité interdit uniquement le doublon exact du même auteur sur la même fiche. Le texte conserve ses espaces internes et sa casse. Tous les utilisateurs authentifiés voient tous les tags, mais les routes vérifient la propriété avant toute modification ou suppression, sans exception administrateur. Les viewers peuvent gérer leurs propres tags sans pouvoir modifier les autres champs du catalogue. La couleur est choisie dans une palette fixe à contraste accessible ; la couleur par défaut est dérivée de manière stable de l’utilisateur.

La recherche catalogue utilise une sous-requête `EXISTS` sur les tags, sans dupliquer les fiches. Le filtre de tag compare le texte exact afin de ne fusionner aucune variante. « Mes tags uniquement » ajoute la condition d’auteur dans la même sous-requête et se combine avec la recherche et le Type. Les badges affichent les initiales de l’auteur et appliquent le filtre de tag au clic.

Le type reste choisi parmi les quatre valeurs fixes. Seuls les administrateurs peuvent le changer dans le formulaire de modification, après confirmation explicite. Les unités, commandes, protocoles et tags conservent leur lien vers le même identifiant de fiche, indépendamment de la Catégorie. Les attributs propres à l’ancien type sont remplacés par ceux du nouveau type, mais leur ancien état et le changement de type sont conservés dans le journal d’audit. Les imports et l’agent continuent de bloquer toute discordance de type non validée.

La quantité d’une unité existante peut être mise à `0` par un éditeur ou un administrateur ; la création conserve un minimum de `1`. La route `POST /catalog/units/<unit_id>/delete` supprime uniquement l’unité après confirmation dans l’interface. Elle conserve la fiche parente, les commandes et les tags, puis journalise `unit.delete` avec les détails de l’unité supprimée. Les viewers n’ont aucun formulaire ni accès à cette route.

## 3. Imports Excel

Un import suit toujours :

1. téléversement dans une zone temporaire ;
2. lecture et normalisation ;
3. rapprochement avec les identifiants stables et références existantes ;
4. prévisualisation des ajouts, modifications, doublons et conflits ;
5. validation explicite par un utilisateur autorisé ;
6. écriture transactionnelle et journalisation ;
7. conservation du rapport d’import.

Les cellules vides n’effacent pas les valeurs existantes, y compris les relations parent/enfant. Tous les doublons de `source_key` dans un lot passent en conflit. Un enfant dont le parent est en conflit passe également en conflit. Toute erreur annule le lot.

Il n’existe pas d’annulation automatique après confirmation. Un lot en attente peut être rejeté sans écriture métier ; après confirmation, la récupération passe par une restauration de sauvegarde contrôlée.

## 4. API agent

L’API `/api/v1` est délibérément plus limitée que l’interface web. Elle expose la recherche catalogue/protocoles/emplacements/tubes de lignées et trois opérations d’import : prévisualiser, relire, confirmer.

Sécurité appliquée dans cet ordre :

- jeton personnel Bearer actif, non expiré et non révoqué ;
- rôle requis pour l’opération ;
- propriété du lot pour un éditeur, sans restriction de propriété pour un admin ;
- profil `agent` uniquement, avec champs sensibles refusés ;
- clé d’idempotence liée au hash exact de la requête ;
- digest de la prévisualisation relue ;
- `approve: true` et, si nécessaire, `allow_conflicts: true` explicite ;
- transaction unique et audit avec l’ID du propriétaire du jeton.

Les commandes, grants, informations administratives et séquences n’ont aucun endpoint agent. Les réponses catalogue filtrent également les attributs de commandes et de séquençage.

Le connecteur Studio utilise `run_as="auto"` : il agit avec la connexion de la personne qui lance la session. La Phase B exige un déploiement hardened ; aucun déploiement n’est créé en Phase A.

## 5. Comptes et grants

L’application conserve une date et une source pour chaque solde de référence. Le solde affiché est une estimation fondée sur ce solde, les ajustements et les commandes postérieures. Il ne remplace pas une réconciliation avec les outils comptables du CEA.

## 6. Langues

Le français est la langue source et la langue par défaut. Un cookie `lab_locale` mémorise `fr` ou `en` pendant un an. L’API utilise ce cookie ou `Accept-Language`.

Une extension Jinja traduit uniquement les fragments statiques des templates au rendu. Les variables métier ne passent pas dans ce mécanisme. Les libellés techniques et messages dynamiques utilisent le filtre `tr` et `app/translations_en.py`. Les valeurs stockées et les contenus saisis ne sont pas modifiés.

L’agent suit la langue de l’utilisateur. Les tests vérifient le rendu anglais, la conservation des données, les attributs HTML et la présence d’une traduction pour chaque texte statique et message constant.

## 7. Sécurité et confidentialité

- authentification et rôles administrateur/éditeur/lecteur ;
- mots de passe hachés et jetons API uniquement hachés ;
- accès restreint aux informations de facturation, livraison, finances et audit ;
- exclusion de ces données des exports communs ;
- aucun secret, fichier source ou donnée personnelle dans Git ;
- journalisation des modifications et consultations sensibles ;
- Compose limité à `127.0.0.1:8000`, sans tunnel ni ingress public ;
- déploiement interne soumis à validation du CEA.

## 8. Sauvegardes et restauration

Les sauvegardes couvrent SQLite, les uploads, les exports communs et un sous-dossier restreint avec commandes, grants, imports, audit, jetons et clés d’idempotence. Un manifeste contient les comptes et empreintes SHA-256.

La restauration vérifie le manifeste, remplace la base et les uploads, puis révoque tous les jetons API restaurés. Une rotation de `SECRET_KEY` est également recommandée pour invalider les sessions web. Une restauration d’essai et des contrôles de comptes sont nécessaires avant toute remise en production.

## 9. Évolutions différées

- emplacements structurés des produits après déménagement ;
- équipements, garanties et maintenance ;
- déploiement de l’agent après accord CEA et validation des prérequis ;
- étiquettes QR et vues de boîtes supplémentaires.

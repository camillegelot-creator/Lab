# Architecture cible

## 1. Limite fonctionnelle

L’application gère les données structurées du laboratoire. Elle ne remplace ni Benchling pour les séquences, ni TalkSpirit pour le suivi de projet, ni les outils comptables du CEA pour les soldes officiels.

Le socle initial couvre les produits, anticorps, plasmides, lignées cellulaires, commandes CG, informations administratives de commande et comptes/grants. Les emplacements structurés hors lignées cellulaires sont différés jusqu’au déménagement.

## 2. Modèle de données

Le modèle distingue :

- **CatalogEntry** : ce qu’est un produit, anticorps, plasmide ou lignée ;
- **PhysicalUnit** : un tube, une fiole ou un stock physique rattaché à une entrée ;
- **StorageLocation** : pièce, congélateur, rack, boîte et position ;
- **Order** et **OrderLine** : historique des commandes et lien vers le catalogue ;
- **OrderAdminInfo** : facturation et livraison, dans un espace restreint ;
- **Protocol** : contenu versionné relié à une ou plusieurs entrées ;
- **GrantAccount** : éligibilité, restrictions, budget et solde estimé ;
- **ImportBatch** et **ImportRow** : source, prévisualisation, validation et résultat ;
- **AuditEvent** : auteur, date, action et valeurs modifiées.

Chaque entrée possède un identifiant interne stable. Les codes `CMD...` ne sont jamais utilisés seuls comme identifiants, car ils recommencent chaque année. Les références fournisseurs sont stockées comme du texte.

## 3. Imports Excel

Un import suit toujours les étapes suivantes :

1. téléversement du classeur dans une zone temporaire ;
2. lecture et normalisation des feuilles et colonnes ;
3. rapprochement avec les identifiants stables et les références existantes ;
4. prévisualisation des ajouts, modifications, doublons et conflits ;
5. validation explicite par un utilisateur autorisé ;
6. écriture transactionnelle et journalisation ;
7. conservation du rapport d’import et possibilité de reversal.

L’agent d’assistance pourra préparer cette prévisualisation, mais ne pourra pas écrire directement en production sans validation.

## 4. Comptes et grants

L’application conserve une date et une source pour chaque solde de référence. Le solde affiché est une estimation fondée sur ce solde et les mouvements saisis postérieurement. Il ne remplace pas une réconciliation avec les outils comptables du CEA.

## 5. Sécurité et confidentialité

- authentification et rôles administrateur/éditeur/lecteur ;
- accès restreint aux informations de facturation, livraison et finances ;
- exclusion de ces données sensibles des exports communs ;
- aucun secret, fichier source ou donnée personnelle dans le dépôt Git ;
- journalisation des consultations et modifications sensibles ;
- déploiement interne soumis à validation du CEA.

## 6. Sauvegardes et réversibilité

Les sauvegardes couvrent la base de données et les fichiers joints. Les exports mensuels CSV s’ajoutent à une sauvegarde automatique sur un stockage validé par le CEA. Une restauration doit être testée avant la mise en production puis périodiquement.

## 7. Évolutions différées

- emplacements structurés des produits après déménagement ;
- équipements, garanties et maintenance ;
- agent Mistral Studio pour préparer les imports, après accord et validation CEA ;
- étiquettes QR et vues de boîtes supplémentaires.

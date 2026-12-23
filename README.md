# Lab

Application web interne destinée à centraliser les données structurées d’un laboratoire de biologie.

## Objectif

Offrir une recherche et des fiches communes pour les produits, anticorps, plasmides et lignées cellulaires, avec leurs commandes, protocoles et emplacements. Benchling reste la référence pour les séquences et TalkSpirit reste l’outil de suivi de projet.

## Périmètre initial

- catalogue des produits et anticorps ;
- fiches plasmides avec liens Benchling et suivi du séquençage ;
- lignées cellulaires, tubes et emplacements à −80 °C ;
- commandes filtrées sur les lignes « Commandé par = CG » ;
- informations de facturation et de livraison dans un espace séparé et restreint ;
- comptes et grants avec éligibilité, restrictions et solde estimé ;
- imports Excel avec prévisualisation et validation humaine ;
- historique des modifications et exports CSV.

Les emplacements structurés des produits, anticorps et plasmides seront ajoutés après le déménagement du laboratoire. Le suivi de projet, les séquences et la comptabilité officielle restent hors de l’application.

## État du projet

Le dépôt est en cours d’initialisation. L’architecture cible et les conventions sont décrites dans [docs/architecture.md](docs/architecture.md).

## Principes

- une source de vérité par type d’information ;
- aucune mise à jour silentieuse depuis un fichier Excel ;
- traçabilité de chaque import et de chaque modification ;
- données sensibles séparées des données communes ;
- formats ouverts et sauvegardes restaurables.

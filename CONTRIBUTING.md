# Contribuer

## Branches et pull requests

- `main` est la branche par défaut.
- Les changements passent par une branche `vibe/<sujet>-<suffixe>` et une pull request.
- Une pull request doit décrire le changement, son périmètre et les vérifications effectuées.

## Règles de développement

- faire le plus petit changement correct et rester dans le périmètre demandé ;
- suivre les conventions du stack choisi et ajouter des tests pour les règles métier ;
- ne jamais commit de secrets, identifiants, fichiers Excel sources ou données personnelles ;
- conserver les imports reproductibles et traçables ;
- ne pas modifier les données de production depuis les tests ;
- documenter toute évolution du modèle de données et tout changement d’import.

## Vérifications

Avant une pull request, exécuter les tests et les contrôles définis dans le README de la version applicative. Signaler précisément toute vérification impossible ou tout échec indépendant du changement.

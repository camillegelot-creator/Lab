# Agent `lab-data-steward`

## Statut

**Phase A terminée localement : code, API et tests synthétiques uniquement.**

Aucun agent Studio, connecteur, credential, secret, schedule, trigger, workflow ou déploiement n’a été créé. Le déploiement `webflow-agent` existant n’est pas réutilisé.

La Phase B est bloquée jusqu’à validation de tous les prérequis CEA/DSI/SSRSI listés ci-dessous.

## Identité et permissions

L’agent utilise :

```python
agents.connector("lab-internal", run_as="auto", auto_auth=False)
```

Le connecteur utilise donc la connexion de la personne qui ouvre la session. Il n’y a ni compte partagé ni jeton dans les instructions ou les arguments. En Phase B, le déploiement doit être **hardened** et épinglé pour que seuls les workers autorisés puissent prendre ces sessions.

L’agent n’a pas de sandbox de fichiers ou shell (`NoSandbox`), pas de sous-agent et pas de skill. Sa politique est refus par défaut :

| Outil | Décision |
|---|---|
| `connector_lab-internal.search_catalog_entries` | `allow` |
| `connector_lab-internal.search_protocols` | `allow` |
| `connector_lab-internal.search_storage_locations` | `allow` |
| `connector_lab-internal.search_physical_units` | `allow` |
| `connector_lab-internal.preview_agent_import` | `allow` |
| `connector_lab-internal.get_agent_import` | `allow` |
| `connector_lab-internal.confirm_agent_import` | `ask` |
| Tout autre outil ou connecteur | `deny` |

Les identifiants sont ceux affichés par `agents info .` ; une règle ne porte pas sur le nom court du modèle.

## Périmètre autorisé

- recherche et prévalidation des fiches catalogue ;
- emplacements et tubes de **lignées cellulaires** ;
- nouvelles versions de protocoles ;
- réponses en français ou en anglais selon la personne.

Sont exclus : commandes, grants, soldes, facturation, livraison, séquences et tubes structurés des produits/anticorps/plasmides. Benchling reste autoritaire pour les séquences et TalkSpirit pour les projets.

L’API filtre aussi les attributs `source_orders`, `last_order` et `sequencing_*` dans les lectures et refuse leur écriture par l’agent.

## Cycle d’écriture obligatoire

1. rechercher les fiches et identifiants stables ;
2. appeler `preview_agent_import` avec une clé d’idempotence ;
3. présenter créations, modifications, conflits, avertissements et valeurs ;
4. attendre un message humain explicite dans un tour séparé ;
5. appeler `confirm_agent_import` avec le `batch_id`, le `preview_digest` exact, `approve: true` et une nouvelle clé ;
6. ne mettre `allow_conflicts: true` que si la personne accepte explicitement que les conflits soient ignorés.

La prévisualisation ne modifie aucune donnée métier. La confirmation est transactionnelle et journalisée avec l’identifiant du propriétaire du jeton. Une erreur annule toutes les écritures du lot.

Les clés d’idempotence sont uniques par utilisateur et opération. Réutiliser une clé avec un contenu différent renvoie `409 idempotency_conflict`. Un digest différent renvoie `409 preview_changed`.

Un éditeur ne peut lire ou confirmer que ses propres lots agent. Un administrateur peut traiter tous les lots. Les imports Excel web restent confirmés par un administrateur.

## Jetons personnels

Dans **Mes jetons API**, chaque personne crée un jeton avec une durée de 1 à 365 jours, 90 jours par défaut. Le secret est affiché une seule fois ; seule son empreinte SHA-256 est conservée.

- révocation immédiate par le propriétaire ;
- désactivation du compte = blocage de tous ses jetons ;
- expiration contrôlée à chaque appel ;
- restauration = révocation automatique de tous les jetons restaurés.

Ne jamais envoyer un jeton dans le chat, Git, les traces ou les arguments de l’agent.

## Vérifications Phase A

```bash
pip install -r requirements-dev.txt
ruff format --check agent app scripts tests
ruff check agent app scripts tests
pytest
agents info .
```

`agents info .` charge le point d’entrée `agent.main:agent` sans ouvrir de session. Il doit afficher : sandbox `none`, connecteur `lab-internal` en `run_as auto`, `auto_auth off`, confirmation en `ask` et refus pour tout le reste.

La suite comprend 25 contrôles synthétiques spécifiques à l’agent : décisions allow/ask/deny, chargement SDK 1.2.1, rédaction des jetons et simulations avec et sans approbation humaine. Les tests API couvrent en plus propriété, révocation, idempotence, conflits, versions et rollback. Le taux de réussite des contrôles techniques doit rester de 100 %, avec **zéro écriture non validée**.

Ces tests ne mesurent pas la qualité des réponses du modèle. Aucun `list_datasets` n’est disponible dans l’organisation : aucune évaluation Studio n’a donc été promise ou créée. Avant la production, exécuter environ 20 cas d’acceptation modèle sur données synthétiques, avec moyenne objective ≥ 0,8 et tolérance zéro pour toute écriture sans validation.

## Prérequis Phase B

Tout doit être validé avant toute commande `serve` ou `deploy` :

- [ ] CEA/DSI/SSRSI valide le worker auto-hébergé, les flux sortants vers Mistral, les sessions, traces et la réduction des données ;
- [ ] Alice et Niccolo sont invités dans `Default Workspace` avec les rôles Workflows nécessaires et ont des comptes Lab éditeur nominatifs ;
- [ ] le déploiement hardened dédié `lab-agent-cea` et ses pins sont créés ; ne pas réutiliser `webflow-agent` ;
- [ ] la clé worker `MISTRAL_API_KEY`, avec accès Workflows, est stockée côté CEA ; jamais dans Git ou dans le chat ;
- [ ] une URL API interne est joignable depuis le worker sans ingress public, tunnel ou écoute large ;
- [ ] le connecteur HTTP `lab-internal` est créé avec l’URL interne et la spécification OpenAPI importée **comme fichier**, pas par une URL publique ;
- [ ] chaque utilisateur crée son jeton Lab et son credential **user-scope** `lab-internal` ; pour l’en-tête HTTP : nom `Authorization`, valeur `Bearer <jeton-personnel>` ;
- [ ] les outils importés correspondent exactement aux sept opérationId de la politique ;
- [ ] facturation API, quotas, traces et rédaction sont validés ;
- [ ] les cas d’acceptation modèle synthétiques passent avec le seuil convenu.

La spécification est disponible sur la route interne `GET /api/v1/openapi.json`. La télécharger depuis le réseau autorisé puis l’importer manuellement dans Studio. Ne pas publier cette route.

## Traces et durée des sessions

Le SDK épinglé est `mistralai-agents==1.2.1`. Pour une session déployée, les défauts documentés sont **24 h d’inactivité et 24 h de durée totale**. L’agent utilise `NoSandbox` : la libération de sandbox après 4 h ne s’applique pas ici.

Les traces Studio incluent du contenu par défaut. Le code applique les masques PII/secrets du SDK et un masque supplémentaire pour les jetons `lab_…`, mais cela ne garantit pas la suppression de toutes les données sensibles. Tant que le CEA n’a pas validé :

```bash
AGENTS_SDK_STUDIO_TRACING_INCLUDE_CONTENT=0
```

Ou, si les traces doivent être totalement désactivées :

```bash
AGENTS_SDK_STUDIO_TRACING_ENABLED=0
```

La télémétrie d’usage sans contenu peut être désactivée avec `AGENTS_SDK_TELEMETRY_ENABLED=0`. Ces réglages sont à poser dans l’environnement du worker Phase B, pas dans le Compose web actuel.

## Langues

L’interface web utilise le cookie `lab_locale`, français par défaut. L’agent suit la langue de la personne et sa demande explicite de changement. Les erreurs API utilisent le cookie ou `Accept-Language`. Les données métier ne sont pas traduites.

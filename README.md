# QueenBee — MongoDB, Redis et PostgreSQL

## Ce que fait le projet

- **Génère les données** avec les trois scripts de `scripts/`.
- **Vérifie les données** avant chargement : champs, plages métier, géographie, formats, liens entre les bases, clé Redis et durée de vie.
- **Charge MongoDB** avec les collections `hives`, `inspections` et `measures`.
- **Charge PostgreSQL/PostGIS** avec les pays, sites, coopératives, utilisateurs, ruches et récoltes.
- **Charge Redis** avec des hashes, listes, zsets, compteurs et métadonnées temporaires.
- **Expose une API applicative** sur le port `8001` :
  - créations, lectures, conflits de version et pagination des inspections ;
  - requêtes MongoDB, pipelines d'agrégation et démo `collMod`/`$ne` ;
  - cache-aside Redis, sessions, révocation, blocage de connexion, limitation de débit et Pub/Sub ;
  - consultations PostgreSQL en lecture seule.
- **Conserve les rejets** dans `data/rejets/` et le rapport de chargement dans `data/rapport_chargement.json`.

Les données par défaut représentent 3 jours, 400 ruches, 96 mesures par ruche et par jour, soit 115 200 mesures valides. Les lignes anormales injectées sont ajoutées comme exemples, puis rejetées par le chargeur.

## Architecture

```text
scripts/generate_mongodb.py
scripts/generate_redis.py
scripts/generate_postgresql.py
                |
                v
       data/ (jeux générés)
                |
                v
api/loader  ── validation et chargement
                |
      +---------+---------+
      v         v         v
   MongoDB     Redis   PostgreSQL
      ^         ^         ^
      +---------+---------+
                |
           api/app
             FastAPI
```

## Arborescence principale

```text
api/
  app/         API applicative FastAPI
  loader/      API de génération, validation et chargement
mongo/
  schemas/     validateurs JSON Schema
  index/       création des index
  pipelines_j2.js
  requetes_j1.js
redis/
  README.md    cache, sessions, limitation et alertes
scripts/
  generate_measures.js
  j1_crud.js
  mongodb_backup.py
docs/
presentation/
```

| Service | Accès local | Rôle |
|---|---|---|
| `mongodb` | `127.0.0.1:27017` | Mesures, ruches et inspections |
| `redis` | réseau Docker uniquement | Cache, sessions, compteurs et alertes |
| `postgres` | `127.0.0.1:5432` | Référentiels relationnels et géographiques |
| `loader` | <http://localhost:8002/docs> | Génération, validation et chargement |
| `tester` | <http://localhost:8001/docs> | API MongoDB/Redis/PostgreSQL |

## Prérequis

- Docker Desktop avec Docker Compose.
- PowerShell sous Windows.
- Optionnellement Python 3.11+ pour les scripts de mesure et les tests locaux.
- Optionnellement `mongosh`, `mongodump` et `mongorestore` pour les mesures/ sauvegardes directement depuis l'hôte.

## Premier lancement sous Windows

À la racine du dépôt :

```powershell
Copy-Item .env.example .env
```

Puis remplacer **toutes** les valeurs `change-me-*` dans `.env` avant le démarrage. Ne jamais committer `.env`.

```powershell
docker compose up --build
```

Au premier lancement :

1. Docker démarre MongoDB, Redis et PostgreSQL.
2. Le générateur produit les jeux dans `data/`.
3. Le loader valide puis charge les données.
4. L'API applicative démarre après le chargement réussi.

Attendre que les services soient disponibles :

```powershell
docker compose ps
Invoke-RestMethod http://localhost:8002/ready
Invoke-RestMethod http://localhost:8001/health
```

Le premier chargement peut prendre plusieurs minutes. Les interfaces utiles sont :

- API applicative : <http://localhost:8001/docs>
- API de chargement : <http://localhost:8002/docs>
- Vue globale : <http://localhost:8001/overview>

## Lancer avec un jeu déjà généré

Si les images sont déjà construites, la commande normale est :

```powershell
docker compose up -d
docker compose logs -f loader tester
```

Par défaut, le loader conserve les données persistantes déjà présentes. MongoDB ne réinsère pas les mesures si `measures` contient déjà des documents.

## Recharger et réinitialiser les données

Cette opération supprime les collections du TP, les clés Redis concernées et les tables PostgreSQL, puis recharge les jeux générés. Elle peut provoquer une perte de données : ne pas l'utiliser avec des données métiers.

Vérifier d'abord que tous les services sont démarrés :

```powershell
docker compose ps
```

Puis :

```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8002/load?reset=true&online=false"
```

Après le rechargement :

- `POST /load?reset=true&online=false` doit répondre avec le rapport JSON.
- `GET /overview` doit retourner les volumes chargés.
- `GET /ready` sur le loader doit répondre `ready`.

## Paramètres principaux

Les paramètres peuvent être ajoutés dans `.env`.

| Variable | Défaut | Effet |
|---|---:|---|
| `SEED` | `42` | Détermine les données synthétiques |
| `N_HIVES` | `400` | Nombre de ruches candidate |
| `DAYS` | `3` | Nombre de jours de mesures |
| `END_DATE` | `2026-12-16` | Dernière date du jeu |
| `DEFECT_RATE` | `0.003` | Taux approximatif de défauts injectés |
| `AUTO_LOAD` | `true` | Charge automatiquement au démarrage du loader |
| `ONLINE_CHECKS` | `auto` | Contrôles REST Countries/Open-Meteo : `auto`, `true` ou `false` |
| `POSTGRES_IMAGE` | image PostGIS | Peut être remplacée par `postgres:16` sur Apple Silicon |

Avec `DEFECT_RATE=0`, les défauts injectés sont supprimés et le jeu est propre.

## Routes importantes

API de chargement sur le port `8002` :

| Méthode | Route | Rôle |
|---|---|---|
| `GET` | `/ready` | Attendre la fin du chargement |
| `GET` | `/status` | Voir l'étape courante |
| `POST` | `/validate` | Valider sans charger |
| `POST` | `/load?reset=true&online=false` | Recharger toutes les bases |
| `GET` | `/report` | Lire le dernier rapport |
| `GET` | `/rejets/mongodb` | Lire les rejets MongoDB |

API applicative sur le port `8001` :

| Méthode | Route | Rôle |
|---|---|---|
| `POST` | `/inspections` | Créer une inspection idempotente |
| `GET` | `/inspections/{id}` | Lire une inspection |
| `GET` | `/ruches/{id}/inspections` | Paginer avec `(date, _id)` |
| `PUT` | `/inspections/{id}` | Modifier avec contrôle de version |
| `POST` | `/mongo/validation/demo` | Démontrer le rejet MongoDB |
| `GET` | `/mongo/injection/demo` | Comparer avant/après la correction `$ne` |
| `GET` | `/mongo/pipelines/match-order/explain/{ruche_id}` | Comparer l'ordre des pipelines |
| `GET` | `/redis/synthese/{site}` | Démontrer le cache-aside |
| `POST` | `/redis/sessions` | Créer une session avec `jti` |
| `POST` | `/redis/auth/login` | Démontrer blocage 429/réinitialisation |
| `GET` | `/postgres/ruches-proches` | Requête géographique PostgreSQL |

## Sécurité

- `.env.example` contient uniquement des valeurs d'exemple. `.env` est ignoré par Git.
- Redis utilise `requirepass`, des utilisateurs ACL séparés `loader`, `tester` et `api`, et n'expose aucun port hôte grâce à `docker-compose.override.yml`.
- PostgreSQL fournit un rôle de lecture seule à l'API.
- MongoDB reste **sans authentification** dans cette remise. Le port est lié à `127.0.0.1` et l'API applique des filtres côté serveur, mais ces filtres ne remplacent pas un compte MongoDB limité.
- L'API limite les appels à 60/minute, bloque temporairement la connexion après cinq échecs et renvoie `429`.
- La publication/abonnement Redis est éphémère : les alertes ne sont pas une source de vérité durable.

## Tests

Depuis Python 3.11 ou 3.12 :

```powershell
py -3.11 -m pip install -r api/loader/requirements.txt -r api/requirements.txt pytest mongomock
py -3.11 -m pytest -q tests
```

Les tests couvrent notamment les générateurs, les validateurs, les rejets, les inspections, l'idempotence, les conflits de version, la pagination, l'injection et les blocages Redis.

## Mesures et sauvegarde

Mesurer les index sur MongoDB :

```powershell
docker cp scripts\measure_indexes.js queenbee-mongodb:/tmp/measure_indexes.js
docker exec -i queenbee-mongodb mongosh --quiet --file /tmp/measure_indexes.js
docker exec queenbee-mongodb rm -f /tmp/measure_indexes.js
```

Mesurer le cache Redis :

```powershell
py -3.11 scripts/measure_cache.py --site Dakar-01 --count 100 --output docs/rapport_cache_resultat.json
```

Vérifier sauvegarde/restauration dans une base temporaire :

```powershell
py -3.11 scripts/mongodb_backup.py --container queenbee-mongodb
```

Les résultats sont documentés dans :

- [Rapport des index MongoDB](docs/rapport_index.md)
- [Rapport du cache Redis](docs/rapport_cache_mesure.md)
- [Résultats JSON du cache](docs/rapport_cache_resultat.json)
- [Rapport PDF du cache](docs/rapport_mesure.pdf)
- [Dictionnaire des données](docs/dictionnaire.md)
- [Gouvernance](docs/gouvernance.md)
- [Support oral de 5 minutes](presentation/presentation_5min.md)

## Arrêt et nettoyage

Arrêter les conteneurs en conservant les données persistantes :

```powershell
docker compose down
```

Arrêter et supprimer les volumes nommés MongoDB, Redis et PostgreSQL :

```powershell
docker compose down -v
```

Cette seconde commande détruit définitivement les données chargées.

## Limites

- MongoDB n'a pas d'authentification dans cette remise.
- Redis est sécurisé uniquement lorsque l'override Compose est appliqué.
- PostgreSQL/PostGIS est un complément justificatif ; il n'apporte pas de point direct au barème.
- Les performances mesurées dépendent de la machine et ne sont pas garanties en production.
- Les sauvegardes locales ne remplacent pas une stratégie de sauvegarde hors hôte, avec rotation et test périodique.

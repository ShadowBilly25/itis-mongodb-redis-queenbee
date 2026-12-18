# Rapport de mesure du cache Redis — QueenBee

## Protocole reproductible

1. Démarrer les services avec `docker compose up --build` et attendre `/ready`.
2. Lancer `python scripts/measure_cache.py --site Dakar-01 --count 100 --output docs/rapport_cache_resultat.json`.
3. Le script effectue au moins 100 appels HTTP identiques à `/redis/synthese/Dakar-01`, relève `INFO stats` avant/après et les compteurs d'agrégations MongoDB du processus API.
4. Le limiteur reste actif à 60 appels/minute ; le script attend automatiquement lorsqu'il reçoit 429. Le compteur de requêtes MongoDB inclut la recherche de ruches et l'agrégation des mesures au cache miss.

## Résultats mesurés localement

| Mesure | Avant les requêtes | Après les requêtes | Variation |
|---|---:|---:|---:|
| Requêtes cache identiques | — | 100 | — |
| Réponses cache | — | 99 hits / 1 miss | — |
| `keyspace_hits` (`INFO stats`) | 306 | 614 | +308 |
| `keyspace_misses` (`INFO stats`) | 7 | 11 | +4 |
| Taux global `Δhits / (Δhits + Δmisses)` | — | — | 308 / 312 = **98,72 %** |
| Requêtes MongoDB du cache | 2 | 4 | +2 |
| Durée du scénario | — | 63,81 s | — |

Le relevé a utilisé l'API déployée sur `127.0.0.1:8001` après rechargement du jeu final. Le limiteur à 60 requêtes/minute explique que 100 appels prennent plus d'une minute. Le JSON brut est conservé dans [rapport_cache_resultat.json](./rapport_cache_resultat.json).

La première requête à clé absente a produit le cache miss et calculé la synthèse ; les 99 appels suivants ont été des hits. Le TTL est aléatoire entre 300 et 420 secondes et l'enregistrement d'une inspection invalide la clé du site.

Le taux demandé par le barème se calcule sur les deltas : `Δhits / (Δhits + Δmisses)`. C'est une statistique Redis globale, pas un compteur exclusif de la clé `synthese:<site>` ; le limiteur et les verrous contribuent aussi aux statistiques. Le compteur `requetes_mongo_cache_delta` isole les requêtes MongoDB déclenchées par ce cache dans le processus API courant. Un relevé unique est indicatif, pas une garantie de performance.

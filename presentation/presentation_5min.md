# Support oral — QueenBee (5 minutes)

> Chiffres observés sur les conteneurs actuellement actifs ; les performances varient selon le poste.

## 0:00–0:40 — Besoin et périmètre

QueenBee suit des ruches, leurs inspections et leurs mesures IoT. MongoDB stocke les documents métiers et les séries de mesures ; Redis sert aux structures temporaires, au cache, aux sessions et aux alertes. PostgreSQL/PostGIS est un complément non requis par le cahier : nous le justifions par les données relationnelles et géographiques, sans le présenter comme le cœur de la notation.

## 0:40–1:30 — Modèle et volume

Les champs conservés sont `ruche_id`, `date`, `temperature`, `humidite` et `poids_kg`. La base contient 400 ruches valides, 891 inspections et 115 200 mesures valides (400 × 96 × 3 jours). Les anomalies sont ajoutées comme lignes séparées puis rejetées : 8 ruches et 346 mesures, sans amputer le jeu conforme. Les inspections embarquent leurs observations et leur bloc `trace`.

## 1:30–2:30 — Intégrité et API

Les validateurs `collMod` rejettent les mesures et inspections mal formées. `POST /inspections` utilise `client_id` et `$setOnInsert` : un rejeu identique ne crée pas de doublon ; un contenu divergent renvoie 409. Les modifications comparent `expected_version` atomiquement. La pagination utilise un curseur stable `(date, _id)`.

Démo : lancer un POST, rejouer le même client_id, puis tenter une version obsolète. La règle est « première écriture gagnante, conflit explicite, relecture puis nouvelle soumission » — pas de fusion silencieuse.

## 2:30–3:35 — Redis et sécurité

La synthèse par site est cache-aside ; son TTL varie de 300 à 420 secondes et un verrou propriétaire protège contre les recalculs concurrents. Une inspection invalide le cache ; une inspection critique publie une alerte. Redis utilise `requirepass`, des ACL séparées et aucun port hôte publié ; l'override a été appliqué et vérifié après recréation. Les sessions ont un `jti` révocable ; cinq erreurs de connexion déclenchent un blocage et l'API est limitée à 60 appels/minute.

Limite assumée : **MongoDB n'a pas d'authentification dans cette remise**. Ses ports hôte sont liés à `127.0.0.1` et l'API filtre les opérations, mais ces mesures ne remplacent pas un compte MongoDB à droits limités. En production, activer authentification et TLS. Redis Pub/Sub n'est pas durable ; MongoDB conserve l'inspection.

## 3:35–4:30 — Mesures locales

Pour l'index, montrer `docs/rapport_index.md` : COLLSCAN avant (115 200 documents examinés), puis IXSCAN (100 documents et 100 clés) ; les temps observés étaient 213 ms et 21 ms, sur une seule exécution. Pour Redis, 100 requêtes identiques ont produit 99 hits et un miss ; `INFO stats` a donné Δhits=308 et Δmisses=4, soit 98,72 % global, et deux requêtes MongoDB supplémentaires. Le scénario a duré 63,81 s, limiteur compris. La sauvegarde/restauration a conservé les comptages de 400 ruches, 891 inspections et 115 200 mesures.

Préciser la machine, le nombre de répétitions et que les temps varient. Ne pas présenter une durée d'une seule exécution comme une garantie.

## 4:30–5:00 — Conclusion et suite

Les compromis sont lisibles : MongoDB pour les documents et mesures, Redis pour les données reconstructibles et rapides, contrôles d'intégrité et rapports reproductibles. Les limites restantes pour une vraie production sont l'authentification MongoDB, la gestion externe des secrets, les sauvegardes hors hôte et une file durable d'alertes.

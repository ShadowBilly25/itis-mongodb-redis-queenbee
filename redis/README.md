# Couche Redis

La logique Redis de l'application se trouve dans `api/app/redis_routes.py` :

- cache-aside de la synthèse par site ;
- TTL variable et verrou avec propriétaire ;
- invalidation et publication d'alertes ;
- sessions avec `jti` ;
- révocation de sessions ;
- blocage après cinq échecs ;
- limitation glissante à 60 requêtes/minute ;
- statistiques `INFO stats`.

La sécurité est déclarée dans `docker-compose.override.yml` :

- mot de passe `requirepass` ;
- utilisateurs `loader`, `tester` et `api` ;
- ACL par clé et par canal ;
- Redis privé sur le réseau Compose, sans port hôte.

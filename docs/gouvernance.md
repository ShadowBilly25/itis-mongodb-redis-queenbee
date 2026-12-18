# Gouvernance des données — QueenBee

## 1. Objet et périmètre

Ce document couvre les données synthétiques de `hives`, `inspections` et `measures` dans MongoDB, les caches et états temporaires Redis, ainsi que les données relationnelles PostgreSQL.

## 2. Responsabilités

| Domaine | Responsable de la donnée | Responsable qualité |
|---|---|---|
| Ruches et mesures MongoDB | Fadel | Fadel |
| Inspections MongoDB | Fadel | Fadel |
| Structures et clés Redis | Lokmane | Lokmane |
| Référentiels PostgreSQL | Lionel | Lionel |
| Secrets et déploiement Compose | Groupe | Groupe |

Les responsables sont des noms de travail du groupe ; ils doivent être confirmés avant la présentation.

## 3. Classification et minimisation

| Classe | Exemples | Traitement |
|---|---|---|
| Public | Statistiques agrégées anonymes | Diffusion après vérification |
| Interne | Mesures, inspections et identifiants de ruches | Accès applicatif nécessaire |
| Sensible | Coordonnées précises d'une ruche, identifiants de session | Limiter l'exposition et la durée de conservation |
| Personnel | Identifiants d'apiculteurs, coordonnées de contact | Ne pas mettre dans Redis ni exposer dans les réponses minimisées |

Les jeux fournis sont synthétiques. Les adresses IP de limitation sont hachées avant leur usage en nom de clé ; les logins de démonstration sont également hachés dans les clés de compteur. Ne jamais journaliser un mot de passe, un jeton complet ou une IP en clair.

## 4. Schémas, qualité et intégrité

Les validateurs JSON Schema MongoDB sont posés par `collMod` sur `measures` et `inspections`, en mode `moderate` et avec action `error`. L'API rejette les erreurs de validation, puis enregistre le rejet dans `data/rejets/mongodb_rejets.jsonl`. Les contrôles inter-bases du chargeur consignent aussi leurs rejets dans `data/rejets/`.

Les inspections ont un UUID `client_id`, une version entière et une trace de création/modification. Le rejeu du même `client_id` et du même contenu ne crée pas de doublon ; le même identifiant avec un contenu divergent renvoie 409. Une modification se fait par comparaison atomique de `expected_version`. La première écriture sur une version gagne ; l'autre client reçoit 409, recharge la version courante et soumet une nouvelle modification. Il n'y a pas de fusion silencieuse.

## 5. Accès et authentification

| Service | Contrôle d'accès livré |
|---|---|
| API d'inspections | Validation de champs, requêtes paramétrées, pagination bornée, 60 requêtes/minute par client |
| Redis | `requirepass`, utilisateurs ACL `loader`, `tester` et `api`, permissions par commande, préfixes de clés et canal |
| PostgreSQL | Rôle de lecture seule et colonnes personnelles retirées de l'API |
| MongoDB | **Pas d'authentification dans le profil fourni** ; voir la limite assumée ci-dessous |

**Limite MongoDB à annoncer à l'oral :** aucun compte MongoDB à droits limités n'est créé dans cette remise. Le port hôte MongoDB est lié à `127.0.0.1`, l'API n'expose que les collections prévues et les filtres sont construits côté serveur. Les filtres de l'API ne remplacent pas une authentification/autorisation MongoDB : un processus ayant accès au réseau Docker peut encore se connecter au serveur. Pour la production, activer TLS, l'authentification et un compte applicatif limité à la base nécessaire.

## 6. Secrets et configuration

Les secrets sont fournis par `.env`, ignoré par Git ; `.env.example` contient uniquement des valeurs de remplacement. Le profil de remise Redis échoue si ses mots de passe ne sont pas définis. Remplacer toutes les valeurs `change-me-*` avant un rendu et ne jamais partager le fichier `.env`. En production, utiliser un gestionnaire de secrets plutôt qu'un fichier local.

## 7. Réseau et exposition

Les ports MongoDB et PostgreSQL restent liés à `127.0.0.1`. `docker-compose.override.yml` retire la publication du port Redis : les API l'atteignent uniquement sur le réseau privé Compose. Après recréation, Redis n'a aucun port hôte publié (vérifié avec `docker compose ps` et une tentative de connexion locale). Les ports HTTP des deux outils pédagogiques sont destinés à un poste local ; ne pas les publier sur une interface réseau non maîtrisée.

## 8. Conservation, cache et sauvegarde

Redis n'est pas la source de vérité. Les sessions expirent, les compteurs ont un TTL de 15 minutes, le limiteur conserve une fenêtre glissante de 60 secondes et les caches utilisent un TTL variable entre 300 et 420 secondes. L'enregistrement d'une inspection invalide la synthèse du site. La clé de verrou est libérée seulement si son propriétaire correspond.

Le Pub/Sub Redis est éphémère : l'alerte critique est publiée à l'enregistrement, mais un abonné absent ne la recevra pas. L'inspection MongoDB reste la trace durable. Le script `scripts/mongodb_backup.py --container queenbee-mongodb` effectue un `mongodump`, un `mongorestore` vers une base isolée, compare les comptages, puis supprime la copie de vérification. Vérification locale : restauration réussie, sans échec, avec des comptages identiques — 400 ruches, 891 inspections et 115 200 mesures.

## 9. Journalisation et réponse aux incidents

Les rejets de validation sont journalisés sans secret. Une réponse 409 indique un conflit de version/idempotence ; 429 indique un blocage de connexion ou une limite de débit ; 503 indique une dépendance indisponible. En cas d'exposition suspectée : arrêter le service, renouveler les secrets concernés, examiner les journaux et les accès, restaurer à partir d'une sauvegarde vérifiée et documenter l'incident. Le projet n'inclut pas encore de SIEM ni de rotation automatique des secrets.

## 10. Revue, limites et évolutions

Avant le rendu, vérifier que les secrets d'exemple ont été remplacés, que les ports et ACL sont effectifs, que les tests de rejet/idempotence/conflit passent, que la sauvegarde est restaurable et que les rapports de mesure contiennent des résultats obtenus localement. Les données synthétiques ne démontrent ni la sécurité d'un déploiement public ni des performances de production. Une mise en production requiert notamment authentification MongoDB, TLS, sauvegardes hors hôte, rotation de secrets, contrôle des droits utilisateurs et supervision.

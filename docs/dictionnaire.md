# Dictionnaire de données — QueenBee

## 1. Classification de sensibilité

| Niveau | Signification dans le TP |
|---|---|
| Public | Donnée destinée à être diffusée publiquement après validation |
| Interne | Donnée opérationnelle non destinée à une diffusion publique |
| Sensible | Donnée dont la divulgation peut créer un risque opérationnel, par exemple la localisation précise des ruches |
| Personnel | Donnée permettant d'identifier directement ou indirectement une personne, par exemple l'identité d'un apiculteur |


## 2. Collection `hives`

| Champ | Type BSON attendu | Description | Exemple indicatif | Sensibilité |
|---|---|---|---|---|
| `_id` | ObjectId | Identifiant MongoDB du document | `ObjectId("...")` | Interne |
| `code` | String | Code métier de la ruche | `"RU-0001"` | Interne |
| `site` | String | Code du site associé | `"Dakar-01"` | Interne |
| `espece` | String | Espèce de l'abeille | `"Apis mellifera"` | Interne |
| `actif` | Boolean | Indique si la ruche est active | `true` | Interne |
| `tags` | Array de String | Étiquettes descriptives | `["eau"]` | Interne |
| `position` | Object GeoJSON | Position géographique de la ruche | `{ type: "Point", coordinates: [-17.4073, 14.6449] }` | **Sensible** |

**Règle géographique :** `position` est un GeoJSON `Point` et `coordinates` suit l'ordre `[longitude, latitude]`. La localisation précise des ruches est sensible, car elle peut faciliter le vol des ruches.

## 3. Collection `inspections`

| Champ | Type BSON attendu | Description | Exemple indicatif | Sensibilité |
|---|---|---|---|---|
| `_id` | ObjectId | Identifiant du document | `ObjectId("...")` | Interne |
| `ruche_id` | String | Code de la ruche inspectée | `"RU-0142"` | Interne |
| `date` | Date BSON après import | Date/heure de l'inspection (chaîne ISO dans le JSON source) | `ISODate("2026-12-16T09:00:00Z")` | Interne |
| `etat` | String | État constaté lors de l'inspection | `"bon"` | Interne |
| `observations` | Array d'objets | Observations structurées, lues avec l'inspection | `[{ type: "couvain", etat: "compact" }]` | Interne |
| `observations[].type` | String | Type d'observation (`couvain`, `varroa`, `note`) | `"varroa"` | Interne |
| `observations[].niveau` | Number, sur l'entrée `varroa` | Niveau de varroa | `2` | Interne |
| `observations[].photos` | Array de String, sur l'entrée `varroa` | Noms des fichiers photo, stockés hors base | `["varroa_0142.jpg"]` | **Sensible** |
| `observations[].texte` | String, sur l'entrée `note` | Note textuelle ; chemin indexé `observations.texte` | `"Activite normale de la colonie. Presence de frelons a surveiller."` | Interne |
| `client_id` | String UUID — si implémenté | Identifiant généré côté client pour l'idempotence hors connexion | `"uuid"` | Interne |
| `version` | Number — si implémenté | Version utilisée pour détecter les conflits | `1` | Interne |
| `auteur_saisie` | Identifiant — si implémenté | Auteur de la saisie | `"user-id"` | **Personnel** |
| `cree_le` | Date — si implémenté | Date de création du document | `ISODate("...")` | Interne |
| `modifie_le` | Date — si implémenté | Date de dernière modification | `ISODate("...")` | Interne |
| `origine` | String — si implémenté | Origine de la saisie (mobile, API, etc.) | `"application_mobile"` | Interne |

Les champs `client_id`, `version`, `auteur_saisie`, `cree_le`, `modifie_le` et `origine` sont des extensions proposées pour les exigences d'idempotence et de traçabilité du jour 2 ; ils ne sont pas présents dans les inspections actuellement importées.

## 4. Collection `measures`

| Champ | Type BSON attendu | Description | Exemple indicatif | Sensibilité |
|---|---|---|---|---|
| `_id` | ObjectId | Identifiant du document | `ObjectId("...")` | Interne |
| `ruche_id` | String | Code de la ruche ayant émis la mesure | `"RU-0001"` | Interne |
| `date` | Date BSON après import | Horodatage de la mesure (chaîne ISO dans le JSON source) | `ISODate("2026-12-14T00:00:00Z")` | Interne |
| `temperature` | Number | Température mesurée | `33.0` à `35.0` dans les données générées | Interne |
| `humidite` | Number | Humidité mesurée | Entre `45.0` et `65.0` dans les données générées | Interne |
| `poids_kg` | Number | Poids mesuré en kilogrammes | Nombre positif dans les données générées | Interne |

## 5. Clés et structures Redis

| Clé / motif | Type Redis | Contenu / rôle | TTL attendu | Sensibilité |
|---|---|---|---|---|
| `synthese:<site>` | String (JSON ou valeur sérialisée) — à confirmer | Cache du rapport/tableau de bord par site | À définir et mesurer | Interne |
| `session:<jti>` | String, Hash ou autre — à confirmer | Session liée à un identifiant de jeton unique (`jti`) ; révocation possible | Au plus tard à l'expiration du jeton | **Sensible** |
| `echecs:<login>` | String compteur | Nombre d'échecs d'authentification par login | Avec expiration | **Personnel** si le login identifie une personne |
| `echecs:ip:<adresse>` | String compteur | Nombre d'échecs par adresse IP | Avec expiration | **Sensible / personnelle** |
| `debit:<ip>` | String compteur ou structure — à confirmer | Compteur de limitation de débit par IP | Fenêtre de limitation | **Sensible / personnelle** |
| `alerte:<site>` ou canal `alertes:<site>` | Pub/Sub (canal, non clé persistante) | Diffusion d'une alerte critique aux abonnés du site | Pas de TTL de clé Pub/Sub | Interne ; contenu à minimiser |
| `<clé de verrou de cache>` | String avec valeur propriétaire | Empêche plusieurs recalculs simultanés du même cache | Courte durée, à définir | Interne |

## 6. Règles de qualité et de traçabilité

| Donnée / règle | Contrôle attendu | Preuve à fournir |
|---|---|---|
| Mesures | Champs obligatoires et types BSON conformes | Validation JSON Schema |
| `temperature` | Valeur dans une plage plausible définie par le groupe | Test d'un document invalide |
| `humidite` | Valeur comprise entre 0 et 100 | Test d'un document invalide |
| `poids_kg` | Valeur strictement positive | Test d'un document invalide |
| Inspection hors connexion | UUID client et écriture idempotente (`$setOnInsert`) | Rejeu de la même saisie sans doublon |
| Conflit de synchronisation | Version et règle de résolution explicite | Scénario de deux saisies concurrentes |
| Rejet de document | Rejet contrôlé et journalisé | Exemple de document refusé et trace |
| Audit | Auteur, dates de création/modification, origine | Exemple de document tracé |

### Contrôles effectués sur les données présentes

Relevé en lecture seule du 16/12/2026 : les 400 ruches, 5 inspections et 115 200 mesures passent les contrôles de structure et de types exécutés ; aucune référence à une ruche absente ni aucune paire mesure (`ruche_id`, `date`) dupliquée n'a été trouvée. Pour les mesures, l'humidité est comprise entre 45 et 65 et le poids entre 24,85 et 45,18 kg ; aucune règle de plage de température n'étant définie par le groupe, seule la plage observée (33 à 35) est rapportée.

Ces contrôles portent sur les données déjà stockées, pas sur le rejet de nouvelles données invalides : les collections n'ont pas de validateur MongoDB. Les tests de rejet, d'idempotence hors connexion, de conflit et d'audit restent à réaliser après implémentation ; les champs `client_id`, `version` et d'audit ne sont pas présents dans les inspections actuelles.

## 7. Propriétaires et responsabilités

| Domaine | Propriétaire (membre du groupe) | Responsable de la qualité | Commentaire |
|---|---|---|---|
| `hives` | `Lionel` | `Lionel` | Référentiel des ruches |
| `inspections` | `Fadel` | `Fadel` | Observations et photos |
| `measures` | `Fadel` | `Fadel` | Mesures IoT |
| Clés Redis | `Lokmane` | `Lokmane` | Cache, sessions, compteurs, alertes |

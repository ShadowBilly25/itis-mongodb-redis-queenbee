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
| `_id` | String UUID | Identifiant stable de l'inspection (copié depuis `client_id` pour les créations via l'API) | `"b7f..."` | Interne |
| `ruche_id` | String | Code de la ruche inspectée | `"RU-0142"` | Interne |
| `date` | Date BSON après import | Date/heure de l'inspection (chaîne ISO dans le JSON source) | `ISODate("2026-12-16T09:00:00Z")` | Interne |
| `etat` | String | État constaté lors de l'inspection | `"bon"` | Interne |
| `observations` | Array d'objets | Observations structurées, lues avec l'inspection | `[{ type: "couvain", etat: "compact" }]` | Interne |
| `observations[].type` | String | Type d'observation (`couvain`, `varroa`, `note`) | `"varroa"` | Interne |
| `observations[].niveau` | Number, sur l'entrée `varroa` | Niveau de varroa | `2` | Interne |
| `observations[].photos` | Array de String, sur l'entrée `varroa` | Noms des fichiers photo, stockés hors base | `["varroa_0142.jpg"]` | **Sensible** |
| `observations[].texte` | String, sur l'entrée `note` | Note textuelle ; chemin indexé `observations.texte` | `"Activite normale de la colonie. Presence de frelons a surveiller."` | Interne |
| `client_id` | String UUID, optionnel sur les imports historiques | Identifiant client d'idempotence ; un rejeu identique ne crée pas de doublon | `"b7f..."` | Interne |
| `version` | Int32 | Version de contrôle optimiste ; incrémentée par modification | `1` | Interne |
| `trace.auteur` | String | Auteur technique ou identifiant de l'auteur | `"API"` | Personnel si nominatif |
| `trace.cree_le` | Date BSON | Date de création conservée à la modification | `ISODate("...")` | Interne |
| `trace.modifie_le` | Date BSON | Date de dernière modification | `ISODate("...")` | Interne |
| `trace.origine` | String | Origine de saisie (application, import, API) | `"api"` | Interne |

Les imports ont déjà `version` et `trace` ; les écritures API ajoutent `client_id`. Les imports historiques peuvent ne pas avoir `client_id`.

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
| `synthese:<site>` | String JSON | Synthèse cache-aside calculée depuis MongoDB ; le modèle de données initial n'est pas chargé | TTL aléatoire 300–420 s, invalide à l'enregistrement d'une inspection | Interne |
| `session:<jti>` | Hash | Session par UUID unique ; révocation par suppression | TTL limité à la durée de session (60–86 400 s) | Sensible |
| `echecs:<empreinte-login>` | String compteur | Compteur de la démo d'authentification ; blocage à 5. Les données générées contiennent aussi des compteurs d'exemple par code utilisateur | 900 s (INCR et EXPIRE atomiques via Lua) | Sensible, sans login en clair dans les clés runtime |
| `debit:<empreinte-ip>` | Zset | Horodatages des appels dans la fenêtre glissante ; les données générées ont des clés d'exemple par minute | 65 s runtime ; seuil de 60 appels/60 s | Sensible, IP non conservée en clair |
| `alertes:<site>` | Canal Pub/Sub | Publication d'une alerte critique après création d'inspection ; le jeu initial comprend aussi une liste récente `alertes:<site>:recentes` | Canal éphémère ; liste initiale TTL 7 jours | Interne ; contenu minimisé |
| `verrou:synthese:<site>` | String UUID propriétaire | Verrou NX/EX pour limiter les recalculs simultanés ; libération Lua conditionnelle au propriétaire | 10 s | Interne |

## 6. Règles de qualité et de traçabilité

| Donnée / règle | Contrôle attendu | Preuve à fournir |
|---|---|---|
| Mesures | Champs obligatoires, types BSON, humidité 0–100 et poids positif | Validateur `collMod`, action `error` |
| `temperature` | Valeur dans une plage plausible définie par le groupe | Test d'un document invalide |
| `humidite` | Valeur comprise entre 0 et 100 | Test d'un document invalide |
| `poids_kg` | Valeur strictement positive | Test d'un document invalide |
| Inspection hors connexion | UUID client et écriture idempotente (`$setOnInsert`) | `POST /inspections` rejoué sans doublon |
| Conflit de synchronisation | Contrôle atomique `expected_version` ; première écriture gagne, l'autre reçoit 409 | Deux modifications concurrentes |
| Rejet de document | Rejet contrôlé et journalisé | Exemple de document refusé et trace |
| Audit | Auteur, dates de création/modification, origine | Exemple de document tracé |

### Contrôles effectués sur les données présentes

Les volumes bruts de chaque génération sont consignés dans `data/mongodb/_manifest.json`. Pour les paramètres par défaut, le jeu validé conserve 400 × 96 × 3 = 115 200 mesures : les anomalies sont ajoutées comme enregistrements distincts puis rejetées, sans retirer les mesures de base. Les décomptes des autres collections dépendent des défauts injectés et figurent dans le manifeste et le rapport de chargement.

Les validateurs MongoDB sont installés par le chargeur sur `measures` et `inspections`. `POST /mongo/validation/demo` provoque un rejet de mesure invalide et journalise l'erreur MongoDB 121. L'API d'inspections applique l'idempotence, le contrôle de version et la pagination par `(date, _id)`.

## 7. Propriétaires et responsabilités

| Domaine | Propriétaire (membre du groupe) | Responsable de la qualité | Commentaire |
|---|---|---|---|
| `hives` | `Lionel` | `Lionel` | Référentiel des ruches |
| `inspections` | `Fadel` | `Fadel` | Observations et photos |
| `measures` | `Fadel` | `Fadel` | Mesures IoT |
| Clés Redis | `Lokmane` | `Lokmane` | Cache, sessions, compteurs, alertes |

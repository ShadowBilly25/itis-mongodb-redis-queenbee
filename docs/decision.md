# Tableau de décision des données - QueenBee

**Exigences J1-04 et J1-05** : pour chacun des sept concepts métier, choix du stockage (PostgreSQL, MongoDB ou Redis) selon le volume, la fréquence de lecture, la structure et les relations ; puis modèle de documents MongoDB (imbriquer ou référencer) pour les inspections, les mesures et le lien ruche / site.

## 1. Question fil rouge

Pour chaque besoin de QueenBee, quel stockage choisir (relationnel, documents ou mémoire) ?

## 2. Tableau de décision

| Concept | Choix | Volume | Lecture | Structure | Relations | Justification |
|---|---|---|---|---|---|---|
| Utilisateurs | PostgreSQL | Faible | Moyenne | Fixe | Fortes (rôles, coopératives, sites) | Intégrité référentielle, contraintes d'unicité, gestion des droits d'accès |
| Sites | PostgreSQL + PostGIS | Faible (8 sites) | Moyenne | Fixe | Fortes (coopératives, ruches) | Géométries et jointures spatiales, cœur du cahier des charges commun |
| Ruches | PostgreSQL (référence) + copie dans MongoDB | Moyen (400) | Élevée | Stable | Forte avec le site | Source de vérité relationnelle ; copie dans MongoDB pour les requêtes `$near` et `$lookup` |
| Mesures | MongoDB | Très élevé (115 200 en 3 jours, environ 14 millions par an) | Écriture massive, lecture par ruche et par période | Uniforme, extensible | Faible (`ruche_id` seulement) | Ingestion rapide, index composé `{ruche_id: 1, date: -1}`, ajout de champs sans migration |
| Inspections | MongoDB | Moyen | Moyenne | Imbriquée et variable (couvain, varroa, note) | Faible | Un document = une inspection complète ; `client_id`, `$setOnInsert`, version et trace apportent idempotence et contrôle de conflit |
| Récoltes | PostgreSQL | Faible | Faible | Fixe | Fortes (ruche, coopérative, lots) | Données comptables et transactionnelles, jointures et contraintes |
| Alertes | Redis Pub/Sub, inspection critique durable dans MongoDB | Éphémère | Temps réel | Simple | Faible (`inspection_id`) | Publication instantanée mais non durable ; le document inspection reste la preuve persistante |

Calcul du volume annuel des mesures : 400 ruches x 96 mesures par jour x 365 jours = 14 016 000.

## 3. Méthode

Quatre critères appliqués à chaque concept :

1. **Volume** : combien de documents ou de lignes, à quel rythme.
2. **Fréquence de lecture** : lecture rare, fréquente, ou temps réel.
3. **Structure** : fixe (colonnes stables) ou variable (tableaux imbriqués, champs optionnels).
4. **Relations** : jointures nombreuses et contraintes d'intégrité, ou entités quasi autonomes.

Règle de lecture : relations fortes et structure fixe orientent vers PostgreSQL ; gros volume, structure souple et faibles relations vers MongoDB ; donnée éphémère ou temps réel vers Redis.

## 4. Trois choix à défendre à l'oral

**Pourquoi pas tout dans MongoDB ?**
Les utilisateurs, les sites et les récoltes ont des relations fortes et des exigences d'intégrité (clés étrangères, unicité, transactions). PostgreSQL les garantit nativement ; MongoDB obligerait à les recoder dans l'application.

**Pourquoi les alertes passent-elles par Redis ?**
La diffusion doit être immédiate vers les services connectés, ce que fait la publication/abonnement. Redis n'est jamais la source de vérité : un abonné déconnecté perd l'événement. L'inspection critique qui a déclenché l'alerte est conservée dans MongoDB.

**Pourquoi les ruches existent-elles à deux endroits ?**
La source de vérité est PostgreSQL. La copie de référence dans MongoDB sert aux requêtes géospatiales (`$near`) et aux jointures avec les inspections et mesures (`$lookup`). Une donnée dupliquée n'a qu'une seule source de vérité.

## 5. Modèle de documents (J1-05)

Règle appliquée : on **imbrique** ce qui est lu ensemble et n'a pas de vie propre en dehors de son parent ; on **référence** ce qui grossit sans limite, ou qui est partagé et vit sa propre vie.

### 5.1 Mesures : un document par mesure

Document d'exemple (collection `measures`) :

```js
{
  ruche_id: "RU-0001",
  date: ISODate("2026-12-16T23:45:00Z"),
  temperature: 33.7,
  humidite: 52.9,
  poids_kg: 30.45
}
```

Options étudiées :

| Option | Forme | Documents (400 ruches, 3 jours) |
|---|---|---|
| A. Un document par mesure (retenue) | `{ruche_id, date, temperature, humidite, poids_kg}` | 115 200 |
| B. Regroupement horaire | `{ruche_id, heure, mesures: [4 éléments]}` | 28 800 |
| C. Regroupement journalier | `{ruche_id, jour, mesures: [96 éléments]}` | 1 200 |

Justification : l'option A simplifie l'écriture indépendante par message capteur, la validation de schéma (J2-03) et les agrégations (J2-01). Une insertion n'est pas idempotente à elle seule ; cette garantie nécessite une clé unique et une stratégie d'upsert. Le regroupement réduirait le nombre de documents et la taille de l'index, mais complique l'écriture (`$push`), la validation des éléments imbriqués et les requêtes (`$unwind`). Si l'on regroupait, la taille du document devrait rester bornée (un regroupement journalier de 96 éléments reste très loin de la limite de 16 Mo).

Non mesuré : la comparaison de taille entre A et C n'a pas été testée dans ce TP. À plus grande échelle, le regroupement ou une collection de séries temporelles deviendrait pertinent.

### 5.2 Inspections : observations imbriquées

Exemple basé sur la structure importée (collection `inspections`) ; `_id` est un UUID chaîne :

```js
{
  _id: "b7f4e97f-9f4d-4480-98a8-19b4fc572961",
  ruche_id: "RU-0142",
  date: ISODate("2026-12-16T09:00:00Z"),
  etat: "bon",
  observations: [
    { type: "couvain", etat: "compact" },
    { type: "varroa", niveau: 2, photos: ["varroa_0142.jpg"] },
    { type: "note", texte: "Activite normale de la colonie. Presence de frelons a surveiller." }
  ]
}
```

Une observation n'existe que dans une inspection et se lit toujours avec elle : elle est donc imbriquée. Les fichiers de photos restent hors base ; seuls leurs noms sont stockés.

Les inspections importées ont un UUID, une version et une trace. L'API ajoute `client_id` UUID aux écritures nouvelles ; le même `client_id` ne crée pas de doublon.

Comparaison avec l'équivalent relationnel :

| | MongoDB (imbriqué) | PostgreSQL (normalisé) |
|---|---|---|
| Lire une inspection | 1 lecture, 0 jointure | 3 tables (`inspection`, `observation`, `photo`), 2 jointures |
| Types d'observation différents | Champs variables, sans colonnes vides | Colonnes nulles ou une table par type |
| Saisie hors connexion | Un document complet envoyé en un bloc | Plusieurs insertions à coordonner |
| Requête transversale (« tous les varroa de niveau 2 ou plus ») | `$elemMatch`, index multikey | Simple avec une table `observation` |

Limite assumée : les requêtes transversales sont plus naturelles en relationnel. La taille reste bornée, car une inspection compte quelques observations.

### 5.3 Lien ruche / site : référencer

Options étudiées :

| Option | Forme | Problème |
|---|---|---|
| Imbriquer le site entier dans chaque ruche | `site: {nom, pays, ...}` | 50 ruches par site dupliquent les mêmes données ; une modification impose de toutes les corriger |
| Référencer par identifiant (retenue) | `site: "Abidjan-02"` | Une jointure (`$lookup`) pour obtenir les détails |
| Mettre toutes les ruches dans le document du site | `ruches: [...]` | Le document grossit sans limite |

Choix : référencer par le code du site, comme dans le jeu de données (`site: 'Abidjan-02'`). Le site a pour source de vérité PostgreSQL (8 sites, faible volume, relations fortes) ; la copie MongoDB ne garde que la clé. Le rapport par site (J2-01c) se fait avec un `$group` sur `site`, sans jointure. Coût assumé : obtenir le pays ou la coopérative d'un site passe par PostgreSQL.

Même logique pour les mesures et les inspections : elles référencent la ruche par `ruche_id` plutôt que d'être imbriquées dans la ruche, car elles s'accumulent de façon continue.

## 6. Récapitulatif du modèle

| Relation | Choix | Raison principale |
|---|---|---|
| Observations vers inspection | Imbriquer | Lues ensemble, taille bornée |
| Photos vers observation | Imbriquer (noms de fichiers) | Les fichiers eux-mêmes restent hors base |
| Mesures vers ruche | Référencer (`ruche_id`) | Croissance illimitée |
| Inspections vers ruche | Référencer (`ruche_id`) | Cycle de vie propre, croissance continue |
| Ruche vers site | Référencer (`site`) | Donnée partagée, source de vérité dans PostgreSQL |

## 7. Limites et points à vérifier

- PostgreSQL et PostGIS ne sont pas implémentés dans ce TP : leur place est argumentée, pas mesurée.
- Le volume annuel est une projection à partir de la cadence du cahier des charges, pas une mesure.
- La synchronisation entre la copie MongoDB des ruches et la base relationnelle reste à concevoir (à vérifier avec l'équipe de développement).
- Le regroupement des mesures (horaire ou journalier) est argumenté mais pas mesuré : aucun chiffre de taille n'est avancé.
- Les index sont mesurés séparément dans `docs/rapport_index.md` (J1-07).
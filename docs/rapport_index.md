# Rapport de mesure des index MongoDB — QueenBee

## 1. Index composé sur les mesures

**Cas d'usage :** récupérer l'historique d'une ruche, filtré par `ruche_id` et trié par date décroissante.

```javascript
const filtre = { ruche_id: "RU-0001" };

// Avant : exécuter sur la copie sans l'index composé
db.measures.find(filtre)
  .sort({ date: -1 })
  .limit(100)
  .explain("executionStats");

// Créer l'index, puis relancer exactement la même requête
db.measures.createIndex({ ruche_id: 1, date: -1 });
db.measures.find(filtre)
  .sort({ date: -1 })
  .limit(100)
  .explain("executionStats");
```

| Indicateur | Copie sans index composé | Copie avec index composé |
|---|---:|---:|
| `nReturned` — documents retournés | `100` | `100` |
| `totalDocsExamined` | `115 200` | `100` |
| `totalKeysExamined` | `0` | `100` |
| `executionTimeMillis` | `213` | `21` |
| Étape / plan observé | `COLLSCAN` + `SORT` | `IXSCAN` (`ruche_id_1_date_-1`) |
| Index utilisé | Aucun index pertinent (`COLLSCAN`) | `ruche_id_1_date_-1` |

**Interprétation :** sur 115 200 mesures, sans l'index composé le plan examine tous les documents et effectue un tri ; avec l'index, il examine 100 clés et 100 documents pour retourner les mêmes 100 résultats. Les durées (`213 ms` et `21 ms`) sont le dernier relevé local, pas une garantie.

## 1.1 Ordre de `$match` vérifié avec `explain`

Le script compare les pipelines `$match → $sort → $limit` et `$sort → $match → $limit` sur la même copie indexée. Ils retournent les mêmes résultats, et `explain("executionStats")` montre pour les deux le même plan gagnant `LIMIT → FETCH → IXSCAN` sur `ruche_id_1_date_-1`, avec 100 documents et 100 clés examinés. MongoDB normalise ici les deux ordres; garder `$match` en premier reste préférable pour la lisibilité et réduit le travail si l'optimiseur ne peut pas déplacer le filtre.

## 2. Index géospatial `2dsphere` sur `hives.position`

**Cas d'usage :** rechercher les ruches situées dans un rayon de 5 km autour de RU-0001. Comme `$near` exige un index géospatial, la comparaison avant/après utilise le même filtre `$geoWithin` sur la copie temporaire.

```javascript
const origine = db.hives.findOne({ code: "RU-0001" }).position;
const filtreZone = {
  position: {
    $geoWithin: {
      $centerSphere: [origine.coordinates, 5000 / 6378137]
    }
  }
};

db.hives.find(filtreZone).explain("executionStats"); // avant
db.hives.createIndex({ position: "2dsphere" });
db.hives.find(filtreZone).explain("executionStats"); // après
```

| Indicateur | Sans index `2dsphere` | Avec index `2dsphere` |
|---|---:|---:|
| `nReturned` | `9` | `9` |
| `totalDocsExamined` | `400` | `11` |
| `totalKeysExamined` | `0` | `18` |
| `executionTimeMillis` | `14` | `6` |
| Plan observé | `COLLSCAN` | `IXSCAN` (`position_2dsphere`) |

**Interprétation :** le filtre circulaire retourne les mêmes 9 ruches ; l'index réduit les documents examinés de 400 à 11 dans ce relevé. `$geoWithin` ne trie pas les résultats par distance et n'est donc pas strictement équivalent à `$near`.

La requête `$near` avec index a également été vérifiée : `nReturned=9`, `totalDocsExamined=9`, `totalKeysExamined=101`, `executionTimeMillis=28`, plan `GEO_NEAR_2DSPHERE` (`position_2dsphere`). Aucun résultat `$near` sans index n'est reporté, car cette requête requiert un index géospatial.

Vérifier que les coordonnées GeoJSON sont dans l'ordre `[longitude, latitude]`.

## 3. Index texte sur `inspections.observations.texte`

**Cas d'usage :** retrouver les inspections dont la note contient le terme `frelon`. MongoDB exige un index texte pour `$text`; le relevé compare donc un scan regex non indexé à `$text` indexé. Ces opérateurs n'ont pas exactement la même sémantique (tokenisation et recherche de phrase).

```javascript
// Avant : exécuter sur la copie sans index texte
db.inspections.find({
  "observations.texte": /frelon/i
}).explain("executionStats");

// Créer l'index, puis exécuter la recherche textuelle
db.inspections.createIndex({ "observations.texte": "text" });
db.inspections.find({
  $text: { $search: "\"frelon\"" }
}).explain("executionStats");
```

| Indicateur | Scan regex sans index texte | `$text` avec index texte |
|---|---:|---:|
| `nReturned` | `1` | `1` |
| `totalDocsExamined` | `5` | `1` |
| `totalKeysExamined` | `0` | `1` |
| `executionTimeMillis` | `4` | `6` |
| Plan observé | `COLLSCAN` | `TEXT_MATCH` / `IXSCAN` (`observations.texte_text`) |

**Interprétation :** les deux recherches trouvent une inspection dans ce petit jeu ; le scan regex examine les 5 documents, alors que `$text` examine une clé et un document. Les temps ne montrent pas de gain sur seulement 5 inspections et ne sont pas strictement comparables compte tenu des opérateurs différents.


## 4. Index de pagination sur les inspections

**Cas d'usage :** paginer les inspections par date décroissante avec `_id` comme critère de tri stable. Comparaison effectuée sur une copie temporaire, avant et après création de l'index.

```javascript
db.inspections.find({})
  .sort({ date: -1, _id: -1 })
  .limit(3)
  .explain("executionStats");

db.inspections.createIndex({ date: -1, _id: -1 });

db.inspections.find({})
  .sort({ date: -1, _id: -1 })
  .limit(3)
  .explain("executionStats");
```

| Indicateur | Sans index | Avec index `date_-1__id_-1` |
|---|---:|---:|
| `nReturned` | `3` | `3` |
| `totalDocsExamined` | `5` | `3` |
| `totalKeysExamined` | `0` | `3` |
| `executionTimeMillis` | `13` | `8` |
| Plan observé | `COLLSCAN` + `SORT` | `IXSCAN` (`date_-1__id_-1`) |

Le plan indexé évite le tri en mémoire dans ce relevé, mais les 5 inspections ne permettent pas de conclure à un bénéfice significatif en production.

## 5. Synthèse des résultats

| Requête | Comparaison | Documents examinés avant | Documents examinés après | Temps avant (ms) | Temps après (ms) | Conclusion |
|---|---|---:|---:|---:|---:|---|
| Historique d'une ruche | `{ ruche_id: 1, date: -1 }` | `115 200` | `100` | `213` | `21` | Moins de documents examinés ; temps indicatif |
| Rayon autour d'une ruche (`$geoWithin`) | `{ position: "2dsphere" }` | `400` | `11` | `14` | `6` | Même résultat, plan indexé après création |
| Proximité triée (`$near`) | `{ position: "2dsphere" }` | Non applicable | `9` examinés / `9` retournés | Non applicable | `28` | `$near` requiert un index géospatial |
| Recherche de texte | Regex vs `$text` | `5` | `1` | `4` | `6` | Opérateurs non équivalents ; aucun gain de temps démontré |
| Pagination des inspections | `{ date: -1, _id: -1 }` | `5` | `3` | `13` | `8` | Plan trié par index ; test sur seulement 5 documents |

## 6. Coût et limites des index

Les index accélèrent certaines lectures, mais ils ont un coût :

- espace disque et mémoire supplémentaires ;
- travail supplémentaire lors des insertions, modifications et suppressions ;
- bénéfice dépendant de la sélectivité des filtres, du volume et de la distribution des données ;
- un index inutilisé ou redondant peut dégrader les écritures sans apporter de gain utile.

## 7. Conclusion

**Index présents dans la base de travail :** `ruche_id_1_date_-1`, `position_2dsphere`, `observations.texte_text`.

**Index de pagination testé uniquement sur copie temporaire :** `date_-1__id_-1`.

**Index écartés :** Aucun index écarté n'a été mesuré dans ce relevé.

**Résultat principal mesuré :** pour l'historique de `RU-0001`, le plan sans index composé examine 115 200 documents, contre 100 documents et 100 clés avec l'index.

**Limites du protocole :** une exécution par scénario, ressources machine non relevées, durées variables ; la comparaison texte emploie deux opérateurs différents et `$geoWithin` n'est pas trié comme `$near`.

**Reproductibilité :** les collections ont été copiées dans une base de test temporaire avant les mesures ; les index y ont été créés uniquement entre les essais « sans » et « avec ». Cette base a été supprimée à la fin. Les résultats restent indicatifs et doivent être répétés pour une conclusion statistique.

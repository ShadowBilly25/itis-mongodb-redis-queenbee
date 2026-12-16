# Modèle de documents MongoDB — QueenBee

## 1. Principes de modélisation

MongoDB porte les inspections, les mesures et une copie de référence des ruches utile aux traitements du TP.

- Une inspection est un document métier autonome. Ses observations sont imbriquées, car elles sont consultées et enregistrées avec l'inspection.
- Une mesure correspond à un événement horodaté. Le modèle de départ recommandé est **un document par mesure** : il permet les insertions, filtres temporels et agrégations par ruche.
- La relation entre une ruche et son site est représentée par une référence (`site` dans le jeu initial). Les informations du site ne sont pas dupliquées dans chaque mesure.
- Les documents Redis ne sont pas des sources de vérité ; ils sont décrits dans `dictionnaire.md`, pas dans les collections MongoDB.
- Les données métier structurantes (utilisateurs, sites, coopératives, récoltes et géométries de référence) restent dans PostgreSQL + PostGIS dans l'architecture cible. Leur implémentation est hors périmètre de ce TP.

## 2. Collection `hives`

### Exemple de document

```javascript
{
  _id: ObjectId("..."),
  code: "RU-0001",
  site: "Dakar-01",
  espece: "Apis mellifera",
  actif: true,
  tags: ["eau"],
  position: {
    type: "Point",
    coordinates: [-17.4073, 14.6449]
  }
}
```

`position` suit le format GeoJSON `Point` : le tableau `coordinates` contient **[longitude, latitude]**, dans cet ordre. Cet exemple reprend une ruche du jeu généré.

### Choix

- `site` est conservé comme référence au site, plutôt que d'embarquer toutes les données du site dans la ruche.
- `tags` est un tableau de chaînes pour les caractéristiques descriptives multiples.
- `position` est un objet GeoJSON afin de permettre les recherches géospatiales.
- La collection peut servir de copie de référence applicative des ruches dans le périmètre MongoDB du TP ; la source de vérité globale du référentiel reste à justifier avec l'architecture PostgreSQL/PostGIS.

## 3. Collection `inspections`

Les observations importées sont embarquées dans un tableau d'objets, avec des entrées de type `couvain`, `varroa` ou `note`. Une inspection est stockée dans un document unique.

### Exemple de document

```javascript
{
  _id: ObjectId("..."),
  ruche_id: "RU-0142",
  date: ISODate("2026-12-16T09:00:00Z"),
  etat: "bon",
  observations: [
    { type: "couvain", etat: "compact" },
    { type: "varroa", niveau: 2, photos: ["varroa_0142.jpg"] },
    {
      type: "note",
      texte: "Activite normale de la colonie. Presence de frelons a surveiller."
    }
  ]
}
```

L'import attribue un `_id` MongoDB au document ; `ruche_id` reste le code chaîne fourni par le JSON. Les dates ISO du fichier source sont converties en dates BSON lors de l'import.

### Choix et règles

- **Imbrication :** les observations et les références de photos appartiennent à l'inspection et sont généralement lues avec elle.
- **Référence :** `ruche_id` relie l'inspection à la ruche sans recopier l'ensemble du document `hives`.
- **Identifiant client :** l'ajout d'un `client_id` UUID est une proposition pour rendre la synchronisation hors connexion idempotente ; ce champ n'est pas présent dans les inspections importées.
- **Version et traçabilité :** `version`, l'auteur, les dates de création/modification et l'origine sont aussi des extensions à implémenter ; ne pas les présenter comme des champs déjà constatés.
- **Conflits :** le groupe doit documenter sa règle de résolution : dernière écriture gagnante, fusion des observations ou arbitrage manuel.

## 4. Collection `measures`

### Exemple de document

```javascript
{
  _id: ObjectId("..."),
  ruche_id: "RU-0001",
  date: ISODate("2026-12-16T23:45:00Z"),
  temperature: 33.7,
  humidite: 52.9,
  poids_kg: 30.45
}
```

### Choix : un document par mesure

Le TP demande de comparer ce choix à un regroupement horaire ou journalier, en veillant à borner la taille des documents.

| Critère | Un document par mesure | Regroupement horaire/journalier |
|---|---|---|
| Écriture | Insertion indépendante par événement | Mise à jour du document de période |
| Lecture temporelle | Filtre direct sur `ruche_id` et `date` | Lecture d'un bloc de mesures |
| Granularité | Fine | Dépend de la période choisie |
| Taille du document | Faible et bornée | Croît avec le nombre de mesures ; doit être bornée |
| Concurrence | Écritures indépendantes | Plusieurs producteurs peuvent modifier le même document |
| Usage adapté | Historique détaillé et ingestion IoT | Lecture fréquente de séries déjà regroupées |

**Décision de départ proposée :** un document par mesure. Le cahier des charges prévoit 96 mesures par ruche et par jour ; le jeu terminal vérifié en contient 288 par ruche sur 3 jours, soit 115 200 mesures. Ce modèle facilite les insertions indépendantes et les comparaisons d'index. Une insertion simple n'est pas idempotente à elle seule : l'idempotence nécessite une clé unique et une stratégie d'upsert.

### Comparaison de taille BSON mesurée

Sur les 115 200 mesures présentes, les variantes ont été calculées avec `$bsonSize`. Les documents regroupés conservent la date de chaque échantillon et ont un `_id` composé de la ruche et de la période.

| Modèle | Documents | Taille BSON totale | Taille maximale d'un document |
|---|---:|---:|---:|
| Un document par mesure | 115 200 | 13 152 924 octets | 115 octets |
| Regroupement horaire (4 mesures) | 28 800 | 12 029 724 octets | 421 octets |
| Regroupement journalier (96 mesures) | 1 200 | 9 233 724 octets | 7 742 octets |

Le regroupement horaire réduit la taille BSON totale d'environ 8,5 %, le regroupement journalier d'environ 29,8 %. Le plus grand document mesuré reste bien inférieur à 16 Mio. Ces chiffres ne comprennent ni les index, ni la compression, ni les frais de stockage physique ; ils ne suffisent donc pas à eux seuls à choisir un modèle.

## 5. Index testés ou proposés

Les index mesures, géospatial et texte sont présents dans la base de travail et leurs mesures figurent dans `rapport_index.md`. L'index de pagination et l'index partiel d'idempotence ont été testés uniquement sur copie temporaire ; ils ne sont pas présents dans la base de travail.

```javascript
// Mesures : historique d'une ruche, du plus récent au plus ancien
db.measures.createIndex({ ruche_id: 1, date: -1 });

// Pagination stable des inspections par date
db.inspections.createIndex({ date: -1, _id: -1 });

// Recherche géospatiale des ruches
db.hives.createIndex({ position: "2dsphere" });

// Recherche textuelle dans les notes d'observation
db.inspections.createIndex({ "observations.texte": "text" });

// Idempotence : ignorer les documents existants sans client_id
db.inspections.createIndex(
  { client_id: 1 },
  { unique: true, partialFilterExpression: { client_id: { $type: "string" } } }
);
```

**Test sur copie temporaire :** un index unique simple sur `client_id` échoue avec `E11000`, car les 5 inspections importées n'ont pas ce champ. L'index unique partiel ci-dessus est accepté ; un premier upsert insère un document, le rejeu de la même clé n'en ajoute pas et un insert direct supplémentaire avec cette clé est rejeté (`E11000`). C'est un test du mécanisme MongoDB proposé, pas de la synchronisation applicative, qui n'est pas implémentée. Si l'identifiant n'est unique qu'au sein d'un utilisateur ou d'une ruche, utiliser un index composé partiel adapté.

L'index de pagination `{ date: -1, _id: -1 }` a aussi été testé sur une copie temporaire ; les résultats sont consignés dans `rapport_index.md`. Le jeu de 5 inspections est trop petit pour conclure à un gain de performance représentatif.

## 6. Comparaison avec le modèle relationnel

| Donnée | MongoDB dans le TP | Équivalent relationnel possible |
|---|---|---|
| Ruche | Document `hives` | Table `hives`, clé étrangère vers `sites` |
| Inspection | Document `inspections`, observations imbriquées | Table `inspections` et tables liées pour observations/photos, ou colonnes JSON |
| Mesure | Document `measures` par événement | Table `measures` avec clé étrangère vers `hives` |
| Site | Référence `site` dans MongoDB ; référentiel relationnel | Table `sites`, géométrie PostGIS |
| Utilisateur | Hors périmètre MongoDB du TP | Table `users` |
| Récolte | Hors périmètre MongoDB du TP | Table `harvests` liée aux ruches/sites |

// mongo/requetes_j1.js
// J1-03 : cinq requêtes MongoDB commentées (base queenbee)
// Lancer : docker exec -i queenbee-mongodb mongosh queenbee --quiet < mongo/requetes_j1.js

// ---------------------------------------------------------------
// 1. COMPARAISON : mesures où le poids dépasse 40 kg
// $gt = plus grand que ($gte, $lt, $lte existent aussi)
// ---------------------------------------------------------------
print("--- 1. Comparaison ($gt) ---");
printjson(db.measures.countDocuments({ poids_kg: { $gt: 40 } }));

// ---------------------------------------------------------------
// 2. $in : ruches appartenant à l'un des deux sites d'Abidjan
// $in = la valeur est dans la liste (équivalent d'un OU sur un même champ)
// $or = OU entre conditions portant sur des champs différents
// ---------------------------------------------------------------
print("--- 2. $in et $or ---");
printjson(db.hives.countDocuments({ site: { $in: ["Abidjan-01", "Abidjan-02"] } }));
printjson(db.hives.countDocuments({ $or: [{ actif: false }, { tags: "mangrove" }] }));

// ---------------------------------------------------------------
// 3. $elemMatch : inspections avec varroa de niveau >= 2
// Sans $elemMatch, les conditions peuvent être satisfaites par
// des ELEMENTS DIFFERENTS du tableau. Avec $elemMatch, elles
// doivent l'être par le MEME élément.
// ---------------------------------------------------------------
print("--- 3. $elemMatch ---");
printjson(
  db.inspections.find(
    { observations: { $elemMatch: { type: "varroa", niveau: { $gte: 2 } } } },
    { ruche_id: 1, date: 1, _id: 0 }
  ).toArray()
);

// ---------------------------------------------------------------
// 4. PROJECTION + TRI + LIMITE : 5 dernières mesures d'une ruche
// projection : { champ: 1 } garde le champ, { _id: 0 } retire l'_id
// sort : -1 = décroissant ; limit : borne le résultat
// Cette requête utilise l'index { ruche_id: 1, date: -1 } (J1-07)
// ---------------------------------------------------------------
print("--- 4. Projection, tri, limite ---");
printjson(
  db.measures.find(
    { ruche_id: "RU-0301" },
    { date: 1, poids_kg: 1, temperature: 1, _id: 0 }
  ).sort({ date: -1 }).limit(5).toArray()
);

// ---------------------------------------------------------------
// 5. { x: null } contre $exists
// { champ: null } trouve les documents où le champ vaut null
//   ET ceux où il est ABSENT.
// { champ: { $exists: false } } ne trouve que ceux où il est ABSENT.
// { champ: { $type: 10 } } ne trouve que ceux où il vaut null.
// Test sur le champ "texte" (présent seulement dans les notes).
// ---------------------------------------------------------------
print("--- 5. null contre $exists ---");
printjson({
  hives_null_sur_champ_absent: db.hives.countDocuments({ proprietaire: null }),
  hives_exists_false:          db.hives.countDocuments({ proprietaire: { $exists: false } }),
  hives_exists_true:           db.hives.countDocuments({ proprietaire: { $exists: true } })
});
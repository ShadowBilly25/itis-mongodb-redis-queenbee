// scripts/j1_crud.js
// J1-02 : cycle CRUD complet. Lancer :
// docker exec -i queenbee-mongodb mongosh queenbee --quiet < scripts/j1_crud.js

// --- CREATE : trois ruches aux caractéristiques différentes ---
db.hives.insertMany([
  { code: "RU-TP01", site: "Dakar-01",   espece: "Apis mellifera",           actif: true,  tags: ["savane"],   position: { type: "Point", coordinates: [-17.45, 14.69] } },
  { code: "RU-TP02", site: "Douala-01",  espece: "Apis mellifera adansonii", actif: false, tags: ["mangrove"], position: { type: "Point", coordinates: [9.70, 4.05] } },
  { code: "RU-TP03", site: "Bouake-01",  espece: "Apis mellifera",           actif: true,  tags: ["foret", "eau"], position: { type: "Point", coordinates: [-5.03, 7.69] } }
]);

// --- CREATE : une inspection ---
const ins = db.inspections.insertOne({
  ruche_id: "RU-TP01",
  date: new Date(),
  etat: "bon",
  observations: [{ type: "couvain", etat: "compact" }]
});
print("Créée : " + ins.insertedId);

// --- READ ---
printjson(db.inspections.findOne({ _id: ins.insertedId }));

// --- UPDATE : passer l'état à "alerte" ---
printjson(db.inspections.updateOne({ _id: ins.insertedId }, { $set: { etat: "alerte" } }));
printjson(db.inspections.findOne({ _id: ins.insertedId }, { etat: 1 }));

// --- DELETE : toujours avec un filtre précis ---
printjson(db.inspections.deleteOne({ _id: ins.insertedId }));

// --- Nettoyage des 3 ruches de test (filtre explicite) ---
printjson(db.hives.deleteMany({ code: { $in: ["RU-TP01", "RU-TP02", "RU-TP03"] } }));
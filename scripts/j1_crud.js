// J1 : exemples Create/Read/Update/Delete sur les collections MongoDB.
// Usage : docker exec -i queenbee-mongodb mongosh queenbee --quiet < scripts/j1_crud.js

const code = "RU-CRUD-DEMO";
db.hives.insertOne({
  code,
  site: "Dakar-01",
  espece: "Apis mellifera",
  actif: true,
  tags: ["savane"],
  position: {type: "Point", coordinates: [-17.4677, 14.7167]}
});

printjson(db.hives.findOne({code}));

db.hives.updateOne({code}, {$set: {actif: false}});
printjson(db.hives.findOne({code}));

db.hives.deleteOne({code});

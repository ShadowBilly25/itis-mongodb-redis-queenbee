// Applique les validateurs JSON Schema par collMod.
// Usage : docker exec -i queenbee-mongodb mongosh queenbee --quiet < mongo/schemas/apply_validators.js

const measuresValidator = {
  $jsonSchema: {
    bsonType: "object",
    required: ["ruche_id", "date", "temperature", "humidite", "poids_kg"],
    properties: {
      ruche_id: {bsonType: "string", minLength: 1},
      date: {bsonType: "date"},
      temperature: {bsonType: ["double", "int", "long", "decimal"]},
      humidite: {bsonType: ["double", "int", "long", "decimal"], minimum: 0, maximum: 100},
      poids_kg: {bsonType: ["double", "int", "long", "decimal"], minimum: 0, exclusiveMinimum: true}
    }
  }
};

const inspectionsValidator = {
  $jsonSchema: {
    bsonType: "object",
    required: ["_id", "ruche_id", "date", "etat", "observations", "version", "trace"],
    properties: {
      _id: {bsonType: "string", pattern: "^[0-9a-fA-F-]{36}$"},
      client_id: {bsonType: "string", pattern: "^[0-9a-fA-F-]{36}$"},
      ruche_id: {bsonType: "string", minLength: 1},
      date: {bsonType: "date"},
      etat: {enum: ["bon", "moyen", "alerte", "critique"]},
      observations: {
        bsonType: "array", minItems: 1,
        items: {
          bsonType: "object", required: ["type"],
          properties: {
            type: {enum: ["couvain", "varroa", "note"]},
            niveau: {bsonType: ["int", "long"], minimum: 0, maximum: 5},
            etat: {bsonType: "string"},
            texte: {bsonType: "string"},
            photos: {bsonType: "array", items: {bsonType: "string"}}
          }
        }
      },
      version: {bsonType: ["int", "long"], minimum: 1},
      trace: {
        bsonType: "object",
        required: ["auteur", "cree_le", "modifie_le", "origine"],
        properties: {
          auteur: {bsonType: "string", minLength: 1},
          cree_le: {bsonType: "date"},
          modifie_le: {bsonType: "date"},
          origine: {bsonType: "string", minLength: 1}
        }
      }
    }
  }
};

for (const collection of ["measures", "inspections"]) {
  if (!db.getCollectionNames().includes(collection)) {
    db.createCollection(collection);
  }
}

printjson(db.runCommand({
  collMod: "measures",
  validator: measuresValidator,
  validationLevel: "moderate",
  validationAction: "error"
}));

printjson(db.runCommand({
  collMod: "inspections",
  validator: inspectionsValidator,
  validationLevel: "moderate",
  validationAction: "error"
}));

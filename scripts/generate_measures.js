// Générateur alternatif MongoDB : 400 × 96 × 3 mesures = 115 200 documents.
// Usage : docker exec -i queenbee-mongodb mongosh queenbee --quiet < scripts/generate_measures.js

const nbRuches = 400;
const mesuresParJour = 96;
const nbJours = 3;
const fin = new Date("2026-12-16T23:45:00Z");

const batch = [];
for (let ruche = 1; ruche <= nbRuches; ruche++) {
  const rucheId = `RU-${String(ruche).padStart(4, "0")}`;
  for (let jour = 0; jour < nbJours; jour++) {
    for (let mesure = 0; mesure < mesuresParJour; mesure++) {
      const date = new Date(fin);
      date.setUTCDate(date.getUTCDate() - (nbJours - 1 - jour));
      date.setUTCHours(0, 0, 0, 0);
      date.setUTCMinutes(mesure * 15);
      batch.push({
        ruche_id: rucheId,
        date,
        temperature: 31 + ((ruche + mesure + jour) % 7) * 0.1,
        humidite: 50 + ((ruche * 3 + mesure) % 20),
        poids_kg: 28 + ((ruche + jour) % 12) * 0.1
      });
    }
  }
}

db.measures.deleteMany({});
const inserted = db.measures.insertMany(batch, {ordered: false});
printjson({inserted: inserted.insertedIds ? Object.keys(inserted.insertedIds).length : 0,
           count: db.measures.countDocuments({})});

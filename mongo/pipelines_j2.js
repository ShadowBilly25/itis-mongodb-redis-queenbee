// Pipelines J2 : moyennes journalières, ruches sans inspection, rapport par site.

function moyenneParJour(rucheId) {
  return [
    {$match: {ruche_id: rucheId}},
    {$group: {
      _id: {$dateTrunc: {date: "$date", unit: "day"}},
      mesures: {$sum: 1},
      temperature: {$avg: "$temperature"},
      humidite: {$avg: "$humidite"},
      poids: {$avg: "$poids_kg"}
    }},
    {$sort: {_id: 1}}
  ];
}

function ruchesSansInspection(jours) {
  return [
    {$match: {actif: true}},
    {$lookup: {
      from: "inspections",
      localField: "code",
      foreignField: "ruche_id",
      as: "inspections"
    }},
    {$addFields: {derniere_inspection: {$max: "$inspections.date"}}},
    {$match: {$expr: {$or: [
      {$eq: ["$derniere_inspection", null]},
      {$lt: ["$derniere_inspection", {$dateSubtract: {startDate: "$$NOW", unit: "day", amount: jours}}]}
    ]}}},
    {$sort: {derniere_inspection: 1, code: 1}}
  ];
}

printjson({
  moyenneParJour: db.measures.aggregate(moyenneParJour("RU-0001")).toArray(),
  ruchesSansInspection: db.hives.aggregate(ruchesSansInspection(30)).toArray()
});

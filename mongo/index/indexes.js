// Index J1/J2 à installer sur la base queenbee.

db.measures.createIndex(
  {ruche_id: 1, date: -1},
  {name: "ruche_id_1_date_-1"}
);

db.hives.createIndex(
  {position: "2dsphere"},
  {name: "position_2dsphere"}
);

db.inspections.createIndex(
  {client_id: 1},
  {unique: true, partialFilterExpression: {client_id: {$type: "string"}},
   name: "uniq_client_id"}
);

db.inspections.createIndex(
  {date: -1, _id: -1},
  {name: "date_id_desc"}
);

db.inspections.createIndex(
  {ruche_id: 1, date: -1, _id: -1},
  {name: "hive_date_id_desc"}
);

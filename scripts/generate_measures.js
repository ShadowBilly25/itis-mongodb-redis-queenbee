// 400 ruches x 96 mesures/jour x 3 jours = 115 200 mesures
const NB_RUCHES = 400, JOURS = 3, PAR_JOUR = 96;

// Générateur pseudo-aléatoire à graine fixe : mêmes données à chaque run
let seed = 42;
function rand() {
  seed = (seed * 1664525 + 1013904223) % 4294967296;
  return seed / 4294967296;
}

const pas = 15 * 60 * 1000; // 15 min = 96 mesures/jour
const debut = new Date("2026-12-14T00:00:00Z");

let lot = [], total = 0;
for (let r = 1; r <= NB_RUCHES; r++) {
  const ruche_id = "RU-" + String(r).padStart(4, "0");
  let poids = 25 + rand() * 20;
  for (let i = 0; i < JOURS * PAR_JOUR; i++) {
    poids += (rand() - 0.5) * 0.05;
    lot.push({
      ruche_id,
      date: new Date(debut.getTime() + i * pas),
      temperature: +(34 + (rand() - 0.5) * 2).toFixed(1),
      humidite: +(55 + (rand() - 0.5) * 20).toFixed(1),
      poids_kg: +poids.toFixed(2)
    });
    if (lot.length === 5000) {
      db.measures.insertMany(lot);
      total += lot.length; lot = [];
    }
  }
}
if (lot.length) { db.measures.insertMany(lot); total += lot.length; }
print("Mesures insérées : " + total);
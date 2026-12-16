// 400 ruches RU-0001..RU-0400 réparties sur 8 sites (3 pays)
let seed = 7;
function rand() {
  seed = (seed * 1664525 + 1013904223) % 4294967296;
  return seed / 4294967296;
}

const sites = [
  { nom: "Dakar-01",    lon: -17.45, lat: 14.69 },
  { nom: "Thies-01",    lon: -16.93, lat: 14.79 },
  { nom: "Abidjan-01",  lon: -4.02,  lat: 5.36  },
  { nom: "Abidjan-02",  lon: -4.01,  lat: 5.35  },
  { nom: "Bouake-01",   lon: -5.03,  lat: 7.69  },
  { nom: "Yaounde-01",  lon: 11.52,  lat: 3.87  },
  { nom: "Douala-01",   lon: 9.70,   lat: 4.05  },
  { nom: "Bafoussam-01",lon: 10.42,  lat: 5.47  }
];
const especes = ["Apis mellifera", "Apis mellifera adansonii"];
const tags = ["foret", "ombre", "savane", "eau", "mangrove"];

const docs = [];
for (let r = 1; r <= 400; r++) {
  const s = sites[(r - 1) % sites.length];
  docs.push({
    code: "RU-" + String(r).padStart(4, "0"),
    site: s.nom,
    espece: especes[Math.floor(rand() * especes.length)],
    actif: rand() > 0.05,
    tags: [tags[Math.floor(rand() * tags.length)]],
    position: {
      type: "Point",
      coordinates: [
        +(s.lon + (rand() - 0.5) * 0.1).toFixed(4),
        +(s.lat + (rand() - 0.5) * 0.1).toFixed(4)
      ]
    }
  });
}
db.hives.insertMany(docs);
print("Ruches insérées : " + docs.length);
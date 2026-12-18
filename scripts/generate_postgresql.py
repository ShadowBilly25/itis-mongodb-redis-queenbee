"""Génère le jeu de données PostgreSQL : data/postgresql/*.csv + schema.sql

Tables : pays, sites, cooperatives, utilisateurs, ruches, recoltes.
Les personnes sont synthétiques (noms usuels, adresses en @beeafrica.example).
Les défauts volontaires ne touchent que des lignes sans dépendants (coordinateurs, récoltes),
pour ne pas casser les clés étrangères.
"""
import csv
import shutil
import time
from datetime import timedelta

from common import *

HERE = Path(__file__).resolve().parent


def write_csv(path: Path, columns: list, rows: list) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow({c: ("" if row[c] is None else row[c]) for c in columns})
    return len(rows)


def build_harvests(world):
    ref = world["ref"]
    rc = ref["recoltes"]
    out = []
    start_global = END_DATE - timedelta(days=410)
    for h in world["hives"]:
        r = rng("recolte", h["code"])
        k = r.choices([0, 1, 2, 3], weights=[25, 35, 25, 15])[0]
        if not h["actif"]:
            k = min(k, 1)
        low = max(start_global, date.fromisoformat(h["installee_le"]))
        span = (END_DATE - low).days
        if span <= 0:
            continue
        for _ in range(k):
            for _try in range(30):
                day = low + timedelta(days=r.randint(0, span))
                if day.month not in rc["mois_hors_saison"].get(h["pays"], []):
                    break
            else:
                continue
            if "mangrove" in h["tags"] and r.random() < 0.7:
                type_miel = "mangrove"
            elif h["pays"] == "CI" and r.random() < 0.15:
                type_miel = "anacarde"
            else:
                type_miel = "toutes_fleurs"
            q_lo, q_hi = rc["quantite_par_type_ruche"][h["type_ruche"]]
            p_lo, p_hi = rc["types_miel"][type_miel]["prix_fcfa_kg"]
            out.append({
                "ruche_code": h["code"],
                "cooperative_id": h["cooperative_id"],
                "date_recolte": day.isoformat(),
                "quantite_kg": round(r.uniform(q_lo, q_hi), 1),
                "type_miel": type_miel,
                "humidite_pct": round(r.uniform(16.5, 19.8), 1),
                "prix_fcfa_kg": int(round(r.uniform(p_lo, p_hi) / 100) * 100),
                "devise": ref["pays"][h["pays"]]["devise"],
            })
    out.sort(key=lambda x: (x["date_recolte"], x["ruche_code"]))
    for i, row in enumerate(out, 1):
        row["id"] = i
    return out


def main():
    t0 = time.time()
    ref = load_reference()
    world = build_world(ref)
    out = DATA_DIR / "postgresql"
    defects = []

    pays = [{"code": c, "nom": p["nom"], "indicatif": p["indicatif"], "devise": p["devise"]}
            for c, p in ref["pays"].items()]
    sites = [{"code": s["code"], "nom": s["nom"], "pays": s["pays"], "latitude": s["lat"], "longitude": s["lon"]}
             for s in world["sites"]]
    coops = world["cooperatives"]
    users = [dict(u) for u in world["users"]]
    hives = [{"code": h["code"], "site_code": h["site"], "cooperative_id": h["cooperative_id"],
              "apiculteur": h["apiculteur"], "espece": h["espece"], "type_ruche": h["type_ruche"],
              "actif": str(h["actif"]).lower(), "latitude": h["lat"], "longitude": h["lon"],
              "installee_le": h["installee_le"]} for h in world["hives"]]
    for u in users:
        u["actif"] = str(u["actif"]).lower()
        u["consentement_donnees"] = str(u["consentement_donnees"]).lower()
    harvests = build_harvests(world)

    # ---- défauts : coordinateurs (aucune ruche n'en dépend)
    coord_idx = [i for i, u in enumerate(users) if u["role"] == "coordinateur"]
    plan = defect_plan(len(coord_idx), ["telephone_invalide", "email_invalide", "role_inconnu", "site_incoherent"],
                       "utilisateurs")
    for j, kind in plan:
        i = coord_idx[j]
        u = users[i]
        if kind == "telephone_invalide":
            u["telephone"] = "+22507123456"  # ancien format à 8 chiffres + préfixe, invalide
        elif kind == "email_invalide":
            u["email"] = "pas-une-adresse"
        elif kind == "role_inconnu":
            u["role"] = "superviseur"
        elif kind == "site_incoherent":
            u["site_code"] = next(s["code"] for s in world["sites"] if s["code"] != u["site_code"])
        defects.append({"fichier": "utilisateurs.csv", "ligne": i + 2, "defaut": kind})

    # ---- défauts : récoltes
    kinds = ["quantite_negative", "prix_hors_plage", "devise_incoherente", "ruche_inconnue",
             "humidite_miel_excessive", "mangrove_hors_zone", "date_avant_installation"]
    for i, kind in defect_plan(len(harvests), kinds, "recoltes"):
        d = harvests[i]
        h = world["hives_by_code"][d["ruche_code"]]
        if kind == "quantite_negative":
            d["quantite_kg"] = -3.5
        elif kind == "prix_hors_plage":
            d["prix_fcfa_kg"] = 90000
        elif kind == "devise_incoherente":
            d["devise"] = "XAF" if d["devise"] == "XOF" else "XOF"
        elif kind == "ruche_inconnue":
            d["ruche_code"] = "RU-9999"
        elif kind == "humidite_miel_excessive":
            d["humidite_pct"] = 35.0
        elif kind == "mangrove_hors_zone":  # miel de mangrove récolté sur un site de l'intérieur des terres
            h2 = next(x for x in world["hives"]
                      if "mangrove" not in world["sites_by_code"][x["site"]]["tags_autorises"])
            d["type_miel"] = "mangrove"
            d["ruche_code"], d["cooperative_id"] = h2["code"], h2["cooperative_id"]
            d["devise"] = ref["pays"][h2["pays"]]["devise"]
            d["date_recolte"] = max(d["date_recolte"], h2["installee_le"])
        elif kind == "date_avant_installation":
            d["date_recolte"] = (date.fromisoformat(h["installee_le"]) - timedelta(days=60)).isoformat()
        defects.append({"fichier": "recoltes.csv", "ligne": i + 2, "defaut": kind})

    counts = {
        "pays": write_csv(out / "pays.csv", ["code", "nom", "indicatif", "devise"], pays),
        "sites": write_csv(out / "sites.csv", ["code", "nom", "pays", "latitude", "longitude"], sites),
        "cooperatives": write_csv(out / "cooperatives.csv", ["id", "nom", "site_code", "cree_le"], coops),
        "utilisateurs": write_csv(out / "utilisateurs.csv",
                                  ["code", "nom", "prenom", "email", "telephone", "role", "cooperative_id", "site_code",
                                   "pays", "actif", "consentement_donnees", "consentement_le", "cree_le"], users),
        "ruches": write_csv(out / "ruches.csv",
                            ["code", "site_code", "cooperative_id", "apiculteur", "espece", "type_ruche", "actif",
                             "latitude", "longitude", "installee_le"], hives),
        "recoltes": write_csv(out / "recoltes.csv",
                              ["id", "ruche_code", "cooperative_id", "date_recolte", "quantite_kg", "type_miel",
                               "humidite_pct", "prix_fcfa_kg", "devise"], harvests),
    }
    for name in ("schema.sql", "schema_postgis.sql"):
        shutil.copyfile(HERE / "sql" / name, out / name)
    write_json(out / "_defauts_injectes.json", {
        "note": "Vérité terrain des défauts volontaires : l'API de validation ne la lit pas.",
        "defaut_rate": DEFECT_RATE, "defauts": defects})
    write_json(out / "_manifest.json", {"seed": SEED, **counts, "defauts_injectes": len(defects)})
    print(f"[postgresql] {counts} défauts={len(defects)} ({time.time() - t0:.1f}s) -> {out}")


if __name__ == "__main__":
    main()

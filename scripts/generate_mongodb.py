"""Génère le jeu de données MongoDB : data/mongodb/{hives,inspections,measures}.jsonl

Noms de champs du dépôt de cours (ruche_id, date, temperature, humidite, poids_kg).
Les dates sont en ISO 8601 UTC ; l'API de chargement les convertit en dates BSON.
Un petit nombre de défauts volontaires est injecté (voir _defauts_injectes.json)
pour que l'API de validation ait de quoi rejeter ; DEFECT_RATE=0 les supprime.
"""
import copy
import time

from common import *


def hive_doc(h):
    return {
        "code": h["code"],
        "site": h["site"],
        "espece": h["espece"],
        "actif": h["actif"],
        "tags": h["tags"],
        "position": hive_position_doc(h),
    }


def main():
    t0 = time.time()
    ref = load_reference()
    world = build_world(ref)
    out = DATA_DIR / "mongodb"
    defects = []

    # ---- hives
    hives = [hive_doc(h) for h in world["hives"]]
    injected_hives = []
    kinds = ["code_invalide", "site_inconnu", "espece_invalide", "tag_incoherent",
             "position_inversee", "position_hors_pays", "position_loin_du_site", "actif_non_booleen"]
    for i, kind in defect_plan(len(hives), kinds, "hives"):
        d, r = copy.deepcopy(hives[i]), rng("def-hive", i)
        site = world["sites_by_code"][d["site"]]
        if kind == "code_invalide":
            d["code"] = f"RU-{r.randint(1, 99)}"
        elif kind == "site_inconnu":
            d["site"] = "Lagos-01"
        elif kind == "espece_invalide":
            d["espece"] = "Apis inconnue"
        elif kind == "tag_incoherent":
            d["tags"] = [r.choice([t for t in ref["ruche"]["tags"] if t not in site["tags_autorises"]])]
        elif kind == "position_inversee":
            d["position"]["coordinates"].reverse()
        elif kind == "position_hors_pays":
            d["position"]["coordinates"] = [2.35, 48.85]
        elif kind == "position_loin_du_site":  # dans le bon pays mais à ~55 km du site
            d["position"]["coordinates"][0] = round(d["position"]["coordinates"][0] + 0.5, 5)
        elif kind == "actif_non_booleen":
            d["actif"] = "oui"
        injected_hives.append(d)
        defects.append({"fichier": "hives.jsonl", "ligne": len(hives) + len(injected_hives), "defaut": kind})
    hives.extend(injected_hives)
    n_hives = write_jsonl(out / "hives.jsonl", hives)

    # ---- inspections
    inspections = build_inspections(world)
    kinds = ["ruche_inconnue", "etat_invalide", "niveau_varroa_hors_echelle", "date_future",
             "auteur_inconnu", "id_non_uuid", "observations_vides", "photo_extension_interdite"]
    for i, kind in defect_plan(len(inspections), kinds, "inspections"):
        d = inspections[i]
        if kind == "ruche_inconnue":
            d["ruche_id"] = "RU-9999"
        elif kind == "etat_invalide":
            d["etat"] = "excellent"
        elif kind == "niveau_varroa_hors_echelle":
            next(o for o in d["observations"] if o["type"] == "varroa")["niveau"] = 9
        elif kind == "date_future":
            d["date"] = "2031-06-15T09:00:00Z"
        elif kind == "auteur_inconnu":
            d["trace"]["auteur"] = "US-9999"
        elif kind == "id_non_uuid":
            d["_id"] = "inspection-123"
        elif kind == "observations_vides":
            d["observations"] = []
        elif kind == "photo_extension_interdite":
            v = next(o for o in d["observations"] if o["type"] == "varroa")
            v["photos"] = ["rapport.exe"]
        defects.append({"fichier": "inspections.jsonl", "ligne": i + 1, "defaut": kind})
    n_insp = write_jsonl(out / "inspections.jsonl", inspections)

    # ---- measures (400 ruches x 96 x 3 jours = 115 200 par défaut)
    measures = []
    for h in world["hives"]:
        measures.extend(measure_series(world, h))
    n_base = len(measures)
    kinds = ["humidite_impossible", "poids_negatif", "temperature_impossible", "ruche_inconnue",
             "date_invalide", "champ_manquant", "doublon"]
    injected = []
    for i, kind in defect_plan(n_base, kinds, "measures"):
        d = copy.deepcopy(measures[i])
        if kind == "humidite_impossible":
            d["humidite"] = 140.0
        elif kind == "poids_negatif":
            d["poids_kg"] = -4.2
        elif kind == "temperature_impossible":
            d["temperature"] = 80.0
        elif kind == "ruche_inconnue":
            d["ruche_id"] = "RU-9999"
        elif kind == "date_invalide":
            d["date"] = "2026-13-45T25:61:00Z"
        elif kind == "champ_manquant":
            del d["humidite"]
        elif kind == "doublon":
            injected.append(d)
            defects.append({"fichier": "measures.jsonl", "ligne": n_base + len(injected), "defaut": kind})
            continue
        injected.append(d)
        defects.append({"fichier": "measures.jsonl", "ligne": n_base + len(injected), "defaut": kind})
    measures.extend(injected)
    n_meas = write_jsonl(out / "measures.jsonl", measures)

    write_json(out / "_defauts_injectes.json", {
        "note": "Vérité terrain des défauts volontaires : l'API de validation ne la lit pas.",
        "defaut_rate": DEFECT_RATE,
        "defauts": defects,
    })
    write_json(out / "_manifest.json", {
        "seed": SEED, "hives": n_hives, "inspections": n_insp, "measures": n_meas,
        "fin": END_DATE.isoformat(), "jours": DAYS, "defauts_injectes": len(defects),
    })
    print(f"[mongodb] hives={n_hives} inspections={n_insp} measures={n_meas} "
          f"défauts={len(defects)} ({time.time() - t0:.1f}s) -> {out}")


if __name__ == "__main__":
    main()

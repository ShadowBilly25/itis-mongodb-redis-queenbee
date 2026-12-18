"""Génère le jeu de données Redis : data/redis/keys.jsonl

Une ligne = une clé : {"key", "type", "value", "ttl"} (ttl en secondes, null = sans expiration).
Rappel du cours : Redis n'est JAMAIS la source de vérité, tout ce fichier est reconstructible
à partir de MongoDB et PostgreSQL. Aucune donnée personnelle dans les clés (axe 7 de la gouvernance) :
les identifiants de connexion sont des codes (US-0001), les adresses IP sont hachées.
"""
import hashlib
import json
import time
from datetime import datetime, timedelta

from common import *


def main():
    t0 = time.time()
    ref = load_reference()
    world = build_world(ref)
    inspections = build_inspections(world)
    now = datetime.combine(END_DATE, dtime(12, 0), tzinfo=UTC)
    lines = []

    def add(key, typ, value, ttl):
        lines.append({"key": key, "type": typ, "value": value, "ttl": ttl})

    # ---- dernier état de chaque ruche (hachage) + dernières mesures pour la synthèse
    last = {}
    for h in world["hives"]:
        m = None
        for m in measure_series(world, h):
            pass
        last[h["code"]] = m
        add(f"ruche:{h['code']}:etat", "hash", {
            "temperature": m["temperature"], "humidite": m["humidite"], "poids_kg": m["poids_kg"],
            "date": m["date"], "actif": "1" if h["actif"] else "0",
        }, 86400)

    # ---- classement des ruches par niveau de risque (ensemble trié)
    by_hive = {}
    for i in inspections:
        by_hive.setdefault(i["ruche_id"], []).append(i)
    end_dt = datetime.combine(END_DATE, dtime(23, 59), tzinfo=UTC)
    scores = []
    for h in world["hives"]:
        if not h["actif"]:
            continue
        insp = by_hive.get(h["code"])
        if insp:
            dernier = insp[-1]
            niveau = next(o["niveau"] for o in dernier["observations"] if o["type"] == "varroa")
            jours = (end_dt - datetime.fromisoformat(dernier["date"].replace("Z", "+00:00"))).days
            bonus = {"critique": 25, "alerte": 10}.get(dernier["etat"], 0)
        else:
            niveau, jours, bonus = 0, 30, 0
        scores.append([h["code"], min(100, 12 * niveau + min(30, jours) + bonus)])
    add("risque:ruches", "zset", scores, None)

    # ---- file d'attente : inspections saisies hors connexion, à synchroniser
    pending = [i["_id"] for i in inspections if i["trace"]["origine"] == "import_papier"][-10:]
    add("file:inspections_a_synchroniser", "list", pending, None)

    # ---- cache de synthèse par site (cache-aside, durée de vie 1 h)
    for s in world["sites"]:
        hs = [h for h in world["hives"] if h["site"] == s["code"]]
        act = [h for h in hs if h["actif"]]
        avg = lambda key: round(sum(last[h["code"]][key] for h in act) / len(act), 1) if act else None
        add(f"synthese:{s['code']}", "string", json.dumps({
            "site": s["code"], "nb_ruches": len(hs), "nb_actives": len(act),
            "temperature_moyenne": avg("temperature"), "humidite_moyenne": avg("humidite"),
            "poids_moyen_kg": avg("poids_kg"), "calculee_le": iso(end_dt),
        }, ensure_ascii=False), 3600)

    # ---- sessions avec identifiant de jeton (jti) ; la clé expire avec le jeton
    r = rng("redis-sessions")
    eligible = [u for u in world["users"] if u["role"] != "administrateur"]
    for u in r.sample(eligible, 30):
        jti = str(uuid.UUID(int=r.getrandbits(128), version=4))
        iat = int(now.timestamp()) - r.randint(0, 1800)
        add(f"session:{jti}", "hash", {"user": u["code"], "role": u["role"], "jti": jti,
                                       "iat": iat, "exp": iat + 3600}, 3600)

    # ---- compteurs d'échecs de connexion (blocage à 5, UC-T01)
    for u in r.sample(eligible, 12):
        add(f"echecs:{u['code']}", "string", str(r.randint(1, ref["redis"]["echecs_max"])), 900)

    # ---- limitation de débit : fenêtre fixe d'une minute, IP hachée (jamais en clair)
    minute = int(now.timestamp()) // 60
    for n in range(10):
        ip_hash = hashlib.sha256(f"10.0.0.{n + 1}".encode()).hexdigest()[:12]
        add(f"debit:{ip_hash}:{minute}", "string", str(r.randint(1, ref["redis"]["debit_max_par_minute"])), 120)

    # ---- alertes récentes par site (les inspections critiques des 30 derniers jours)
    limit = end_dt - timedelta(days=30)
    by_site = {}
    for i in inspections:
        if i["etat"] == "critique" and datetime.fromisoformat(i["date"].replace("Z", "+00:00")) >= limit:
            h = world["hives_by_code"][i["ruche_id"]]
            motif = "couvain absent" if any(o.get("etat") == "absent" for o in i["observations"]) else "varroa élevé"
            by_site.setdefault(h["site"], []).append(json.dumps(
                {"ruche": h["code"], "site": h["site"], "niveau": "critique", "motif": motif,
                 "date": i["date"], "inspection_id": i["_id"]}, ensure_ascii=False))
    for site, msgs in by_site.items():
        add(f"alertes:{site}:recentes", "list", list(reversed(msgs)), 604800)  # plus récente d'abord

    # ---- défauts volontaires
    kinds = ["cle_avec_email", "ttl_absent", "ttl_trop_long", "compteur_hors_limite",
             "ruche_inconnue", "score_hors_borne", "site_inconnu", "session_utilisateur_inconnu"]
    defects = []
    cand = {
        "cle_avec_email": [i for i, l in enumerate(lines) if l["key"].startswith("echecs:")],
        "ttl_absent": [i for i, l in enumerate(lines) if l["key"].startswith("session:")],
        "ttl_trop_long": [i for i, l in enumerate(lines) if l["key"].startswith("synthese:")],
        "compteur_hors_limite": [i for i, l in enumerate(lines) if l["key"].startswith("debit:")],
        "ruche_inconnue": [i for i, l in enumerate(lines) if l["key"].startswith("ruche:")],
        "site_inconnu": [i for i, l in enumerate(lines) if l["key"].startswith("alertes:")],
        "session_utilisateur_inconnu": [i for i, l in enumerate(lines) if l["key"].startswith("session:")],
    }
    if DEFECT_RATE > 0:
        used = set()
        rd = rng("redis-defauts")
        for kind in kinds:
            if kind == "score_hors_borne":
                lz = next(l for l in lines if l["key"] == "risque:ruches")
                member = rd.randrange(len(lz["value"]))
                lz["value"][member][1] = 150
                defects.append({"fichier": "keys.jsonl", "ligne": lines.index(lz) + 1,
                                "defaut": kind, "membre": lz["value"][member][0]})
                continue
            i = next(c for c in rd.sample(cand[kind], len(cand[kind])) if c not in used)
            used.add(i)
            l = lines[i]
            if kind == "cle_avec_email":
                l["key"] = "echecs:" + world["users_by_code"][l["key"].split(":")[1]]["email"]
            elif kind == "ttl_absent":
                l["ttl"] = None
            elif kind == "ttl_trop_long":
                l["ttl"] = 86400
            elif kind == "compteur_hors_limite":
                l["value"] = "500"
            elif kind == "ruche_inconnue":
                l["key"] = "ruche:RU-9999:etat"
            elif kind == "site_inconnu":
                l["key"] = "alertes:Lagos-01:recentes"
            elif kind == "session_utilisateur_inconnu":
                l["value"]["user"] = "US-9999"
            defects.append({"fichier": "keys.jsonl", "ligne": i + 1, "defaut": kind})

    out = DATA_DIR / "redis"
    n = write_jsonl(out / "keys.jsonl", lines)
    write_json(out / "_defauts_injectes.json", {
        "note": "Vérité terrain des défauts volontaires : l'API de validation ne la lit pas.",
        "defaut_rate": DEFECT_RATE, "defauts": defects})
    write_json(out / "_manifest.json", {"seed": SEED, "cles": n, "defauts_injectes": len(defects)})
    print(f"[redis] cles={n} défauts={len(defects)} ({time.time() - t0:.1f}s) -> {out}")


if __name__ == "__main__":
    main()

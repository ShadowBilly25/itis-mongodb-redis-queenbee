"""Modèle du monde QueenBee, partagé par les trois générateurs.

Tout est déterministe : une graine fixe (SEED) donne toujours les mêmes données,
chaque entité ayant son propre flux aléatoire (rng("hive", 12), rng("user", 3)...).
Les trois bases partagent ainsi les mêmes ruches, sites, utilisateurs et coopératives.

Les valeurs plausibles (températures, prix, formats de téléphone...) viennent de
reference/reference.json, qui cite ses sources.
"""
import hashlib
import json
import math
import os
import random
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
REFERENCE_FILE = Path(os.environ.get("REFERENCE_FILE", "/reference/reference.json"))
SEED = int(os.environ.get("SEED", "42"))
N_HIVES = int(os.environ.get("N_HIVES", "400"))
DAYS = int(os.environ.get("DAYS", "3"))
END_DATE = date.fromisoformat(os.environ.get("END_DATE", "2026-12-16"))
DEFECT_RATE = float(os.environ.get("DEFECT_RATE", "0.003"))
N_COOPS = 25
UTC = timezone.utc

COOP_STYLES = ["Les Butineuses", "Miel d'Or", "Nectar Vert", "Union Apicole"]
NOTES_OK = [
    "Activité normale de la colonie.",
    "Colonie populeuse, bonnes réserves de miel.",
    "Reine vue, ponte régulière.",
    "Floraison en cours, bon butinage.",
    "Hausse bien remplie, récolte à prévoir.",
]
NOTES_WARN = [
    "Présence de frelons à surveiller.",
    "Quelques fourmis à l'entrée, protection à renforcer.",
    "Varroa visible sur les abeilles, traitement à planifier.",
    "Couvain irrégulier, reine à vérifier.",
    "Traces d'humidité dans la ruche.",
]
NOTES_CRIT = [
    "Infestation forte, traitement immédiat nécessaire.",
    "Colonie affaiblie, risque d'effondrement.",
    "Absence de couvain, reine probablement perdue.",
]


# ---------------------------------------------------------------- utilitaires
def rng(*parts) -> random.Random:
    """Flux aléatoire indépendant et reproductible pour une entité donnée."""
    digest = hashlib.sha256("|".join(map(str, (SEED,) + parts)).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def load_reference() -> dict:
    with open(REFERENCE_FILE, encoding="utf-8") as f:
        return json.load(f)


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(c for c in text.lower() if c.isalnum())


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


def write_jsonl(path: Path, records) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
            n += 1
    return n


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def defect_plan(n: int, kinds: list, name: str):
    """Choisit quels enregistrements recevront un défaut volontaire.

    Chaque type de défaut apparaît au moins une fois (pour que l'API ait
    quelque chose à rejeter) ; DEFECT_RATE=0 produit un jeu propre.
    """
    if DEFECT_RATE <= 0 or n == 0:
        return []
    n_def = min(n, max(len(kinds), round(DEFECT_RATE * n)))
    idx = rng("defauts", name).sample(range(n), n_def)
    return [(i, kinds[k % len(kinds)]) for k, i in enumerate(idx)]


# ---------------------------------------------------------------- le monde
def make_phone(pays: str, r: random.Random) -> str:
    digits = lambda k: "".join(str(r.randint(0, 9)) for _ in range(k))
    if pays == "SN":
        return "+221" + r.choice(["70", "75", "76", "77", "78"]) + digits(7)
    if pays == "CI":
        return "+2250" + r.choice(["1", "5", "7"]) + digits(8)
    return "+2376" + digits(8)  # CM


def build_world(ref: dict | None = None) -> dict:
    ref = ref or load_reference()
    sites = ref["sites"]
    sites_by_code = {s["code"]: s for s in sites}
    n_sites = len(sites)

    # --- coopératives : 25, réparties en tourniquet sur les 8 sites
    coops = []
    for i in range(N_COOPS):
        site = sites[i % n_sites]
        r = rng("coop", i)
        coops.append({
            "id": i + 1,
            "nom": f"Coopérative {COOP_STYLES[(i // n_sites) % len(COOP_STYLES)]} de {site['nom']}",
            "site_code": site["code"],
            "cree_le": (date(2014, 1, 1) + timedelta(days=r.randrange(0, 365 * 8))).isoformat(),
        })

    # --- utilisateurs
    users = []
    domain = ref["utilisateurs"]["domaine_email_synthetique"]

    def add_user(role, site_code, coop_id, pays):
        n = len(users) + 1
        r = rng("user", n)
        p = ref["pays"][pays]
        prenom, nom = r.choice(p["prenoms"]), r.choice(p["noms"])
        cree = datetime(2019, 1, 1, tzinfo=UTC) + timedelta(days=r.randrange(0, 365 * 7), minutes=r.randrange(1440))
        users.append({
            "code": f"US-{n:04d}",
            "nom": nom,
            "prenom": prenom,
            "email": f"{slug(prenom)}.{slug(nom)}{n}@{domain}",
            "telephone": make_phone(pays, r),
            "role": role,
            "cooperative_id": coop_id,
            "site_code": site_code,
            "pays": pays,
            "actif": True,
            "consentement_donnees": True,
            "consentement_le": (cree.date() + timedelta(days=r.randrange(0, 10))).isoformat(),
            "cree_le": iso(cree),
        })

    for _ in range(2):  # administrateurs : siège de l'association, pays fixé arbitrairement
        add_user("administrateur", None, None, "CI")
    for s in sites:
        add_user("gestionnaire", s["code"], None, s["pays"])
    for c in coops:
        add_user("coordinateur", c["site_code"], c["id"], sites_by_code[c["site_code"]]["pays"])
    for c in coops:
        for _ in range(5 if c["id"] <= 20 else 4):
            add_user("apiculteur", c["site_code"], c["id"], sites_by_code[c["site_code"]]["pays"])
    users_by_code = {u["code"]: u for u in users}

    apiculteurs_by_site = {}
    for u in users:
        if u["role"] == "apiculteur":
            apiculteurs_by_site.setdefault(u["site_code"], []).append(u)

    # --- ruches : 400, affectées aux sites en tourniquet
    hives = []
    for k in range(1, N_HIVES + 1):
        site = sites[(k - 1) % n_sites]
        r = rng("hive", k)
        owner = r.choice(apiculteurs_by_site[site["code"]])
        tags = [r.choice(site["tags_autorises"])]
        if r.random() < 0.25:
            extra = r.choice(site["tags_autorises"])
            if extra not in tags:
                tags.append(extra)
        hives.append({
            "code": f"RU-{k:04d}",
            "site": site["code"],
            "pays": site["pays"],
            "cooperative_id": owner["cooperative_id"],
            "apiculteur": owner["code"],
            "espece": r.choices(ref["ruche"]["especes"], weights=[15, 85])[0],
            "type_ruche": r.choices(ref["ruche"]["types"], weights=[50, 30, 20])[0],
            "actif": r.random() > 0.05,
            "tags": tags,
            "lon": round(site["lon"] + r.uniform(-0.05, 0.05), 5),
            "lat": round(site["lat"] + r.uniform(-0.05, 0.05), 5),
            "installee_le": (date(2019, 1, 1) + timedelta(days=r.randrange(0, 365 * 7 + 180))).isoformat(),
        })

    return {
        "ref": ref,
        "sites": sites,
        "sites_by_code": sites_by_code,
        "cooperatives": coops,
        "users": users,
        "users_by_code": users_by_code,
        "hives": hives,
        "hives_by_code": {h["code"]: h for h in hives},
    }


# ---------------------------------------------------------------- mesures
def start_datetime() -> datetime:
    return datetime.combine(END_DATE - timedelta(days=DAYS - 1), dtime(0, 0), tzinfo=UTC)


def measure_series(world: dict, hive: dict):
    """Mesures d'une ruche toutes les 15 minutes (96 par jour), dans les plages du référentiel."""
    ref = world["ref"]
    site = world["sites_by_code"][hive["site"]]
    cadence = ref["mesures"]["cadence_minutes"]
    steps = DAYS * 24 * 60 // cadence
    r = rng("mesures", hive["code"])
    w_lo, w_hi = ref["ruche"]["poids_vide_kg"][hive["type_ruche"]]
    w_vide = r.uniform(w_lo, w_hi)
    t_lo, t_hi = site["temp_ambiante_c"]
    h_lo, h_hi = site["humidite_ruche_pct"]
    if hive["actif"]:
        temp_base = r.uniform(33.6, 34.8)
        hum_base = r.uniform(h_lo, h_hi)
        w_base = w_vide + r.uniform(6, 22)  # colonie + réserves
    else:  # ruche désertée : la température suit l'air ambiant
        temp_base = (t_lo + t_hi) / 2
        hum_base = r.uniform(h_lo - 5, h_hi)
        w_base = w_vide
    drift = 0.0
    t0 = start_datetime()
    for i in range(steps):
        dt = t0 + timedelta(minutes=i * cadence)
        hour = dt.hour + dt.minute / 60
        if hive["actif"]:
            temp = temp_base + 0.35 * math.sin(2 * math.pi * (hour - 14) / 24) + r.gauss(0, 0.2)
            temp = min(35.9, max(32.2, temp))
            hum = hum_base - 3 * math.sin(2 * math.pi * (hour - 14) / 24) + r.gauss(0, 0.8)
        else:
            temp = temp_base + (t_hi - t_lo) / 2 * 0.9 * math.sin(2 * math.pi * (hour - 14) / 24) + r.gauss(0, 0.2)
            hum = hum_base + r.gauss(0, 1.0)
        drift += r.gauss(0.0006, 0.01)
        weight = w_base + drift - 0.12 * math.sin(2 * math.pi * (hour - 6) / 24) + r.gauss(0, 0.03)
        yield {
            "ruche_id": hive["code"],
            "date": iso(dt),
            "temperature": round(temp, 1),
            "humidite": round(min(99.0, max(30.0, hum)), 1),
            "poids_kg": round(weight, 2),
        }


# ---------------------------------------------------------------- inspections
def build_inspections(world: dict) -> list:
    """Inspections de terrain. ~20 % des ruches n'ont rien depuis plus de 30 jours,
    pour que le pipeline « ruches sans inspection depuis 30 jours » ne soit pas vide."""
    ref = world["ref"]
    out = []
    for hive in world["hives"]:
        r = rng("insp", hive["code"])
        k = r.choices([0, 1, 2, 3, 4], weights=[5, 15, 30, 30, 20])[0]
        if not hive["actif"]:
            k = min(k, 1)
        old = r.random() < 0.20
        newest = END_DATE - timedelta(days=35 if old else 0)
        oldest = END_DATE - timedelta(days=90)
        span = (newest - oldest).days
        for _ in range(k):
            day = oldest + timedelta(days=r.randint(0, span))
            when = datetime.combine(day, dtime(7, 0), tzinfo=UTC) + timedelta(minutes=r.randint(0, 599))
            niveau = r.choices(range(6), weights=[45, 30, 15, 7, 2, 1])[0]
            if hive["actif"]:
                couvain = r.choices(["compact", "irregulier", "absent"], weights=[78, 20, 2])[0]
                if couvain == "absent" or niveau >= 4:
                    etat = "critique"
                elif niveau == 3 or (couvain == "irregulier" and niveau >= 2):
                    etat = "alerte"
                elif niveau == 2 or couvain == "irregulier":
                    etat = "moyen"
                else:
                    etat = "bon"
            else:
                couvain, niveau, etat = "absent", r.choice([0, 1]), "moyen"
            varroa = {"type": "varroa", "niveau": niveau}
            if niveau >= 2:
                varroa["photos"] = [f"varroa_{hive['code'][3:]}_{n}.jpg" for n in range(1, r.randint(1, 3) + 1)]
            if not hive["actif"]:
                texte = "Ruche vide, colonie partie."
            elif etat == "critique":
                texte = r.choice(NOTES_CRIT)
            elif etat in ("alerte", "moyen"):
                texte = r.choice(NOTES_WARN)
            else:
                texte = r.choice(NOTES_OK)
            created = when + timedelta(minutes=r.randint(2, 40))
            out.append({
                "_id": str(uuid.UUID(int=r.getrandbits(128), version=4)),
                "ruche_id": hive["code"],
                "date": iso(when),
                "etat": etat,
                "observations": [
                    {"type": "couvain", "etat": couvain},
                    varroa,
                    {"type": "note", "texte": texte},
                ],
                "version": 1,
                "trace": {
                    "auteur": hive["apiculteur"],
                    "cree_le": iso(created),
                    "modifie_le": iso(created),
                    "origine": r.choices(ref["inspections"]["origines"], weights=[92, 8])[0],
                },
            })
    out.sort(key=lambda d: (d["date"], d["ruche_id"]))
    return out


def hive_position_doc(h: dict) -> dict:
    return {"type": "Point", "coordinates": [h["lon"], h["lat"]]}

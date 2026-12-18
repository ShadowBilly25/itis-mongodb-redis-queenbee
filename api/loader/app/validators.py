"""Validation de conformité des trois jeux de données contre reference/reference.json.

Deux niveaux :
  - erreur        : l'enregistrement est rejeté (journalisé dans data/rejets/), il n'est pas chargé ;
  - avertissement : l'enregistrement est chargé mais compté dans le rapport.

PostgreSQL est validé en premier : c'est la source de vérité (utilisateurs, sites, ruches).
Les contrôles de MongoDB et de Redis s'appuient sur ses lignes valides (intégrité inter-bases).
"""
import csv
import json
import re
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

UTC = timezone.utc
DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
PII_RE = re.compile(r"@|\s|\+\d{6,}")


# ------------------------------------------------------------------ outils
def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(a))


def parse_dt(v):
    if not isinstance(v, str) or not DT_RE.match(v):
        return None
    try:
        return datetime.fromisoformat(v[:-1] + "+00:00")
    except ValueError:
        return None


def parse_date(v):
    try:
        return date.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def to_bool(v):
    return {"true": True, "false": False}.get(str(v).lower())


def is_uuid(v):
    try:
        return isinstance(v, str) and str(uuid.UUID(v)) == v.lower()
    except ValueError:
        return False


class Result:
    """Résultat de validation d'un fichier."""
    EXEMPLES = 3

    def __init__(self, nom):
        self.nom = nom
        self.total = self.valides = self.rejets = 0
        self.regles = Counter()
        self.avertissements = Counter()
        self.exemples = {}
        self.rejected = []

    def ok(self, warnings=()):
        self.total += 1
        self.valides += 1
        for w in warnings:
            self.avertissements[w] += 1

    def ko(self, ligne, regles, rec):
        self.total += 1
        self.rejets += 1
        for r in regles:
            self.regles[r] += 1
            ex = self.exemples.setdefault(r, [])
            if len(ex) < self.EXEMPLES:
                ex.append(ligne)
        self.rejected.append({"fichier": self.nom, "ligne": ligne, "regles": list(regles), "extrait": rec})

    def resume(self):
        return {
            "total": self.total, "valides": self.valides, "rejets": self.rejets,
            "taux_rejet_pct": round(100 * self.rejets / self.total, 2) if self.total else 0.0,
            "regles_en_erreur": dict(self.regles.most_common()),
            "avertissements": dict(self.avertissements.most_common()),
            "exemples_lignes": self.exemples,
        }


def read_csv(path: Path):
    with open(path, encoding="utf-8", newline="") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):
            yield i, row


def read_jsonl(path: Path):
    """Produit (ligne, enregistrement ou None si JSON illisible)."""
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                yield i, json.loads(line)
            except json.JSONDecodeError:
                yield i, None


class Ctx:
    """Lignes valides de PostgreSQL, base de l'intégrité inter-bases."""

    def __init__(self, ref, now):
        self.ref, self.now = ref, now
        self.ref_sites = {s["code"]: s for s in ref["sites"]}
        self.sites, self.coops, self.users, self.hives = {}, {}, {}, {}


# ------------------------------------------------------------------ PostgreSQL
def validate_postgresql(ref, pg_dir: Path, now: datetime):
    ctx = Ctx(ref, now)
    res, valid = {}, {}
    today = now.date()
    roles = ref["utilisateurs"]["roles"]
    email_re = re.compile(ref["utilisateurs"]["email_regex"])
    code_re = re.compile(ref["ruche"]["code_regex"])

    def table(name, rows, check):
        r = Result(f"{name}.csv")
        kept = []
        for ligne, row in rows:
            errs, warns, extra = check(ligne, row)
            if errs:
                r.ko(ligne, errs, row)
            else:
                r.ok(warns)
                kept.append(row)
                if extra is not None:
                    yield_store(name, row, extra)
        res[name + ".csv"], valid[name] = r, kept

    store = {}

    def yield_store(name, row, extra):
        store.setdefault(name, {})[row[extra]] = row

    # --- pays
    def chk_pays(l, row):
        p, e = ref["pays"].get(row["code"]), []
        if not p:
            e.append("pays_inconnu")
        else:
            if row["devise"] != p["devise"]:
                e.append("devise_incoherente")
            if row["indicatif"] != p["indicatif"]:
                e.append("indicatif_incoherent")
        return e, [], None

    table("pays", read_csv(pg_dir / "pays.csv"), chk_pays)

    # --- sites
    def chk_sites(l, row):
        s, e = ctx.ref_sites.get(row["code"]), []
        lat, lon = to_float(row["latitude"]), to_float(row["longitude"])
        if not s:
            return ["site_inconnu"], [], None
        if row["pays"] != s["pays"]:
            e.append("pays_incoherent")
        if lat is None or lon is None:
            e.append("coordonnees_non_numeriques")
        else:
            bb = ref["pays"][s["pays"]]["bbox"]
            if not (bb["lon"][0] <= lon <= bb["lon"][1] and bb["lat"][0] <= lat <= bb["lat"][1]):
                e.append("coordonnees_hors_pays")
            if abs(lat - s["lat"]) > 0.001 or abs(lon - s["lon"]) > 0.001:
                e.append("ecart_avec_referentiel")
        return e, [], "code"

    table("sites", read_csv(pg_dir / "sites.csv"), chk_sites)
    ctx.sites = store.get("sites", {})

    # --- coopératives
    seen_names = set()

    def chk_coops(l, row):
        e = []
        if to_int(row["id"]) is None:
            e.append("id_invalide")
        if row["site_code"] not in ctx.sites:
            e.append("site_inconnu_ou_rejete")
        if row["nom"] in seen_names:
            e.append("nom_en_double")
        if parse_date(row["cree_le"]) is None:
            e.append("date_invalide")
        if not e:
            seen_names.add(row["nom"])
        return e, [], "id"

    table("cooperatives", read_csv(pg_dir / "cooperatives.csv"), chk_coops)
    ctx.coops = store.get("cooperatives", {})

    # --- utilisateurs
    seen_codes, seen_emails = set(), set()

    def chk_users(l, row):
        e, w = [], []
        if not re.match(r"^US-\d{4}$", row["code"]) or row["code"] in seen_codes:
            e.append("code_invalide_ou_en_double")
        if row["role"] not in roles:
            e.append("role_inconnu")
        if not email_re.match(row["email"]) or row["email"] in seen_emails:
            e.append("email_invalide_ou_en_double")
        p = ref["pays"].get(row["pays"])
        if not p:
            e.append("pays_inconnu")
        elif not re.match(p["telephone"]["regex_e164"], row["telephone"]):
            e.append("telephone_non_conforme_au_pays")
        if row["consentement_donnees"] != "true":
            e.append("consentement_absent")
        if row["role"] != "administrateur":
            s = ctx.sites.get(row["site_code"])
            if s is None:
                e.append("site_inconnu_ou_rejete")
            elif s["pays"] != row["pays"]:
                e.append("pays_different_du_site")
        if row["role"] in ("apiculteur", "coordinateur"):
            c = ctx.coops.get(row["cooperative_id"])
            if c is None:
                e.append("cooperative_inconnue_ou_rejetee")
            elif c["site_code"] != row["site_code"]:
                e.append("site_incoherent_avec_cooperative")
        if to_bool(row["actif"]) is None:
            e.append("actif_non_booleen")
        if parse_date(row["consentement_le"]) is None:
            e.append("date_consentement_invalide")
        if not e:
            seen_codes.add(row["code"])
            seen_emails.add(row["email"])
        return e, w, "code"

    table("utilisateurs", read_csv(pg_dir / "utilisateurs.csv"), chk_users)
    ctx.users = store.get("utilisateurs", {})

    # --- ruches
    seen_hives = set()

    def chk_hives(l, row):
        e, w = [], []
        if not code_re.match(row["code"]) or row["code"] in seen_hives:
            e.append("code_invalide_ou_en_double")
        s = ctx.sites.get(row["site_code"])
        if s is None:
            e.append("site_inconnu_ou_rejete")
        c = ctx.coops.get(row["cooperative_id"])
        if c is None:
            e.append("cooperative_inconnue_ou_rejetee")
        elif s is not None and c["site_code"] != row["site_code"]:
            e.append("site_incoherent_avec_cooperative")
        u = ctx.users.get(row["apiculteur"])
        if u is None or u["role"] != "apiculteur":
            e.append("apiculteur_inconnu_ou_non_apiculteur")
        elif u["site_code"] != row["site_code"]:
            e.append("apiculteur_d_un_autre_site")
        if row["espece"] not in ref["ruche"]["especes"]:
            e.append("espece_invalide")
        if row["type_ruche"] not in ref["ruche"]["types"]:
            e.append("type_ruche_invalide")
        if to_bool(row["actif"]) is None:
            e.append("actif_non_booleen")
        lat, lon = to_float(row["latitude"]), to_float(row["longitude"])
        rs = ctx.ref_sites.get(row["site_code"])
        if lat is None or lon is None:
            e.append("coordonnees_non_numeriques")
        elif rs:
            bb = ref["pays"][rs["pays"]]["bbox"]
            if not (bb["lon"][0] <= lon <= bb["lon"][1] and bb["lat"][0] <= lat <= bb["lat"][1]):
                e.append("coordonnees_hors_pays")
            elif haversine_km(lat, lon, rs["lat"], rs["lon"]) > rs["rayon_max_km"]:
                e.append("coordonnees_trop_loin_du_site")
        d = parse_date(row["installee_le"])
        if d is None or d > today:
            e.append("date_installation_invalide")
        if not e:
            seen_hives.add(row["code"])
        return e, w, "code"

    table("ruches", read_csv(pg_dir / "ruches.csv"), chk_hives)
    ctx.hives = store.get("ruches", {})

    # --- récoltes
    rc = ref["recoltes"]
    seen_ids = set()

    def chk_harvest(l, row):
        e, w = [], []
        rid = to_int(row["id"])
        if rid is None or rid in seen_ids:
            e.append("id_invalide_ou_en_double")
        h = ctx.hives.get(row["ruche_code"])
        if h is None:
            e.append("ruche_inconnue_ou_rejetee")
        elif to_int(row["cooperative_id"]) != to_int(h["cooperative_id"]):
            e.append("cooperative_differente_de_la_ruche")
        d = parse_date(row["date_recolte"])
        if d is None or d > today + timedelta(days=1):
            e.append("date_invalide_ou_future")
        elif h is not None:
            if d < parse_date(h["installee_le"]):
                e.append("recolte_avant_installation")
            site_pays = ctx.ref_sites[h["site_code"]]["pays"]
            if d.month in rc["mois_hors_saison"].get(site_pays, []):
                w.append("recolte_hors_saison")
        q = to_float(row["quantite_kg"])
        qr = rc["quantite_kg_par_recolte"]
        if q is None or not (qr["dur_exclu_min"] < q <= qr["dur_max"]):
            e.append("quantite_hors_bornes")
        elif q > qr["normal_max"]:
            w.append("quantite_inhabituelle")
        t = rc["types_miel"].get(row["type_miel"])
        price = to_int(row["prix_fcfa_kg"])
        pr = rc["prix_fcfa_kg"]
        if t is None:
            e.append("type_miel_inconnu")
        if price is None or not (pr["dur_min"] <= price <= pr["dur_max"]):
            e.append("prix_hors_bornes")
        if t is not None and h is not None:
            site = ctx.ref_sites[h["site_code"]]
            if "tag_requis" in t and t["tag_requis"] not in site["tags_autorises"]:
                e.append("type_miel_incompatible_avec_la_zone")
            if "pays" in t and site["pays"] not in t["pays"]:
                e.append("type_miel_incompatible_avec_le_pays")
            if price is not None and not (t["prix_fcfa_kg"][0] <= price <= t["prix_fcfa_kg"][1]):
                w.append("prix_hors_fourchette_du_type")
        hum = to_float(row["humidite_pct"])
        hr = rc["humidite_miel_pct"]
        if hum is None or not (hr["dur_min"] <= hum <= hr["dur_max"]):
            e.append("humidite_miel_hors_bornes")
        elif hum > hr["normal_max"]:
            w.append("humidite_miel_au_dessus_de_20_pct")
        if h is not None:
            want = ref["pays"][ctx.ref_sites[h["site_code"]]["pays"]]["devise"]
            if row["devise"] != want:
                e.append("devise_incoherente_avec_le_pays")
        if not e:
            seen_ids.add(rid)
        return e, w, None

    table("recoltes", read_csv(pg_dir / "recoltes.csv"), chk_harvest)
    return res, valid, ctx


# ------------------------------------------------------------------ MongoDB
def validate_mongodb(ctx: Ctx, mongo_dir: Path):
    ref, now = ctx.ref, ctx.now
    res, valid = {}, {"hives": [], "inspections": [], "measures": []}
    code_re = re.compile(ref["ruche"]["code_regex"])
    photo_re = re.compile(ref["inspections"]["photos"]["regex"])
    insp = ref["inspections"]
    ms = ref["mesures"]

    # ---- hives
    r = Result("hives.jsonl")
    seen = set()
    for ligne, d in read_jsonl(mongo_dir / "hives.jsonl"):
        if not isinstance(d, dict):
            r.ko(ligne, ["json_illisible"], None)
            continue
        e, w = [], []
        code = d.get("code")
        if not isinstance(code, str) or not code_re.match(code):
            e.append("code_invalide")
        elif code in seen:
            e.append("code_en_double")
        elif code not in ctx.hives:
            e.append("ruche_absente_du_referentiel_postgresql")
        site = ctx.ref_sites.get(d.get("site"))
        if site is None:
            e.append("site_inconnu")
        elif code in ctx.hives and ctx.hives[code]["site_code"] != d["site"]:
            e.append("site_different_de_postgresql")
        if d.get("espece") not in ref["ruche"]["especes"]:
            e.append("espece_invalide")
        if not isinstance(d.get("actif"), bool):
            e.append("actif_non_booleen")
        tags = d.get("tags")
        if not isinstance(tags, list) or not tags or any(t not in ref["ruche"]["tags"] for t in tags):
            e.append("tags_invalides")
        elif site is not None and any(t not in site["tags_autorises"] for t in tags):
            e.append("tag_incoherent_avec_la_zone")
        pos = d.get("position")
        c = pos.get("coordinates") if isinstance(pos, dict) else None
        if not (isinstance(pos, dict) and pos.get("type") == "Point" and isinstance(c, list)
                and len(c) == 2 and all(is_num(x) for x in c)):
            e.append("position_geojson_invalide")
        elif site is not None:
            lon, lat = c
            bb = ref["pays"][site["pays"]]["bbox"]
            if not (bb["lon"][0] <= lon <= bb["lon"][1] and bb["lat"][0] <= lat <= bb["lat"][1]):
                e.append("position_hors_pays")
            elif haversine_km(lat, lon, site["lat"], site["lon"]) > site["rayon_max_km"]:
                e.append("position_trop_loin_du_site")
            elif code in ctx.hives:
                p = ctx.hives[code]
                if abs(float(p["longitude"]) - lon) > 1e-4 or abs(float(p["latitude"]) - lat) > 1e-4:
                    w.append("position_differente_de_postgresql")
        if e:
            r.ko(ligne, e, d)
        else:
            seen.add(code)
            r.ok(w)
            valid["hives"].append(d)
    res["hives.jsonl"] = r

    # ---- inspections
    r = Result("inspections.jsonl")
    seen = set()
    limit = now + timedelta(days=insp["tolerance_date_future_jours"])
    for ligne, d in read_jsonl(mongo_dir / "inspections.jsonl"):
        if not isinstance(d, dict):
            r.ko(ligne, ["json_illisible"], None)
            continue
        e, w = [], []
        _id = d.get("_id")
        if not is_uuid(_id):
            e.append("id_non_uuid")
        elif _id in seen:
            e.append("id_en_double")
        hive = ctx.hives.get(d.get("ruche_id"))
        if hive is None:
            e.append("ruche_inconnue")
        when = parse_dt(d.get("date"))
        if when is None:
            e.append("date_invalide")
        elif when > limit:
            e.append("date_dans_le_futur")
        elif hive is not None and when.date() < parse_date(hive["installee_le"]):
            w.append("inspection_avant_installation")
        if d.get("etat") not in insp["etats"]:
            e.append("etat_invalide")
        if not (isinstance(d.get("version"), int) and not isinstance(d.get("version"), bool) and d["version"] >= 1):
            e.append("version_invalide")
        obs = d.get("observations")
        niveau = couvain = None
        if not isinstance(obs, list) or not obs:
            e.append("observations_vides")
        else:
            for o in obs:
                if not isinstance(o, dict) or o.get("type") not in insp["types_observation"]:
                    e.append("type_observation_inconnu")
                    continue
                t = o["type"]
                if t == "couvain":
                    couvain = o.get("etat")
                    if couvain not in insp["couvain_etats"]:
                        e.append("couvain_etat_invalide")
                elif t == "varroa":
                    niveau = o.get("niveau")
                    vr = insp["varroa_niveau"]
                    if not (isinstance(niveau, int) and not isinstance(niveau, bool) and vr["min"] <= niveau <= vr["max"]):
                        e.append("varroa_niveau_hors_echelle")
                    photos = o.get("photos", [])
                    if not isinstance(photos, list) or len(photos) > insp["photos"]["max_par_observation"] \
                            or any(not isinstance(p, str) or not photo_re.match(p) for p in photos):
                        e.append("photos_invalides")
                elif t == "note":
                    txt = o.get("texte")
                    if not isinstance(txt, str) or len(txt) > insp["note_max_caracteres"]:
                        e.append("note_invalide")
        tr = d.get("trace")
        if not isinstance(tr, dict):
            e.append("trace_absente")
        else:
            u = ctx.users.get(tr.get("auteur"))
            if u is None:
                e.append("auteur_inconnu")
            elif u["role"] not in ("apiculteur", "coordinateur"):
                e.append("auteur_sans_droit_de_saisie")
            elif hive is not None and u["site_code"] != hive["site_code"]:
                e.append("auteur_d_un_autre_site")
            c1, c2 = parse_dt(tr.get("cree_le")), parse_dt(tr.get("modifie_le"))
            if c1 is None or c2 is None or c2 < c1:
                e.append("trace_dates_invalides")
            elif when is not None and c1 < when:
                w.append("saisie_avant_la_visite")
            if tr.get("origine") not in insp["origines"]:
                e.append("origine_inconnue")
        if not e and isinstance(niveau, int):
            if d["etat"] == "bon" and niveau >= 4:
                w.append("etat_bon_malgre_varroa_eleve")
            if d["etat"] == "critique" and niveau < 4 and couvain != "absent":
                w.append("etat_critique_sans_motif_visible")
        if e:
            r.ko(ligne, e, d)
        else:
            seen.add(_id)
            r.ok(w)
            valid["inspections"].append(d)
    res["inspections.jsonl"] = r

    # ---- measures
    r = Result("measures.jsonl")
    seen = set()
    last = {}
    cad = timedelta(minutes=ms["cadence_minutes"])
    T, H, P = ms["temperature_c"], ms["humidite_pct"], ms["poids_kg"]
    required = ("ruche_id", "date", "temperature", "humidite", "poids_kg")
    for ligne, d in read_jsonl(mongo_dir / "measures.jsonl"):
        if not isinstance(d, dict):
            r.ko(ligne, ["json_illisible"], None)
            continue
        e, w = [], []
        missing = [k for k in required if k not in d]
        if missing:
            r.ko(ligne, ["champ_manquant"], d)
            continue
        hive = ctx.hives.get(d["ruche_id"])
        if hive is None:
            e.append("ruche_inconnue")
        when = parse_dt(d["date"])
        if when is None:
            e.append("date_invalide")
        elif when > now + timedelta(days=1):
            e.append("date_dans_le_futur")
        t, h, p = d["temperature"], d["humidite"], d["poids_kg"]
        if not is_num(t) or not (T["dur_min"] <= t <= T["dur_max"]):
            e.append("temperature_impossible")
        if not is_num(h) or not (H["dur_min"] <= h <= H["dur_max"]):
            e.append("humidite_impossible")
        if not is_num(p) or not (P["dur_exclu_min"] < p <= P["dur_max"]):
            e.append("poids_impossible")
        key = (d["ruche_id"], d["date"])
        if not e and key in seen:
            e.append("doublon_ruche_date")
        if e:
            r.ko(ligne, e, d)
            continue
        seen.add(key)
        actif = to_bool(hive["actif"])
        if actif and not (T["normal_min"] <= t <= T["normal_max"]):
            w.append("temperature_hors_plage_couvain")
        if not (H["normal_min"] <= h <= H["normal_max"]):
            w.append("humidite_hors_plage_usuelle")
        if not (P["normal_min"] <= p <= P["normal_max"]):
            w.append("poids_hors_plage_usuelle")
        prev = last.get(d["ruche_id"])
        if prev and when - prev[0] == cad and abs(p - prev[1]) > P["saut_max_kg"]:
            w.append("saut_de_poids_suspect")
        last[d["ruche_id"]] = (when, p)
        r.ok(w)
        valid["measures"].append(d)
    res["measures.jsonl"] = r
    return res, valid


# ------------------------------------------------------------------ Redis
def validate_redis(ctx: Ctx, redis_dir: Path):
    ref, now = ctx.ref, ctx.now
    rr = ref["redis"]
    prefixes = {k: (re.compile(v["pattern"]), v) for k, v in rr["prefixes"].items()}
    r = Result("keys.jsonl")
    valid, seen = [], set()
    ranges = ref["mesures"]

    for ligne, d in read_jsonl(redis_dir / "keys.jsonl"):
        if not isinstance(d, dict):
            r.ko(ligne, ["json_illisible"], None)
            continue
        e, w = [], []
        key, typ, value, ttl = d.get("key"), d.get("type"), d.get("value"), d.get("ttl")
        if not isinstance(key, str) or typ not in ("string", "hash", "list", "zset", "set"):
            r.ko(ligne, ["enregistrement_malforme"], d)
            continue
        if PII_RE.search(key):
            e.append("donnee_personnelle_dans_la_cle")
        prefix = key.split(":")[0]
        spec = prefixes.get(prefix)
        if spec is None:
            e.append("prefixe_inconnu")
            r.ko(ligne, e, d)
            continue
        pat, conf = spec
        if not pat.match(key):
            e.append("nom_de_cle_non_conforme")
        if key in seen:
            e.append("cle_en_double")
        if typ != conf["type"]:
            e.append("type_redis_inattendu")
        if conf["ttl_requis"]:
            if ttl is None:
                e.append("ttl_absent")
            elif not (is_num(ttl) and 0 < ttl <= conf["ttl_max"]):
                e.append("ttl_hors_bornes")
        if e:
            r.ko(ligne, e, d)
            continue

        parts = key.split(":")
        cleaned = d
        if prefix == "ruche":
            h = ctx.hives.get(parts[1])
            if h is None:
                e.append("ruche_inconnue")
            elif not isinstance(value, dict) or not all(k in value for k in ("temperature", "humidite", "poids_kg", "date")):
                e.append("etat_ruche_incomplet")
            else:
                T, H, P = ranges["temperature_c"], ranges["humidite_pct"], ranges["poids_kg"]
                if not (is_num(value["temperature"]) and T["dur_min"] <= value["temperature"] <= T["dur_max"]
                        and is_num(value["humidite"]) and H["dur_min"] <= value["humidite"] <= H["dur_max"]
                        and is_num(value["poids_kg"]) and P["dur_exclu_min"] < value["poids_kg"] <= P["dur_max"]):
                    e.append("mesure_hors_bornes")
                if parse_dt(value["date"]) is None:
                    e.append("date_invalide")
        elif prefix == "risque":
            items, good = value if isinstance(value, list) else [], []
            if not isinstance(value, list):
                e.append("valeur_invalide")
            for m in items:
                if not (isinstance(m, list) and len(m) == 2 and m[0] in ctx.hives and is_num(m[1]) and 0 <= m[1] <= 100):
                    r.avertissements["membre_risque_rejete"] += 1
                    r.rejected.append({"fichier": r.nom, "ligne": ligne, "regles": ["membre_risque_invalide"],
                                       "extrait": m})
                    r.regles["membre_risque_invalide"] += 1
                    r.exemples.setdefault("membre_risque_invalide", []).append(ligne)
                else:
                    good.append(m)
            if not good and not e:
                e.append("classement_vide")
            cleaned = {**d, "value": good}
        elif prefix == "file":
            if not isinstance(value, list) or not all(is_uuid(x) for x in value):
                e.append("identifiants_non_uuid")
        elif prefix == "synthese":
            site = ctx.ref_sites.get(parts[1])
            try:
                s = json.loads(value)
            except (TypeError, json.JSONDecodeError):
                s = None
            if site is None:
                e.append("site_inconnu")
            elif not isinstance(s, dict):
                e.append("valeur_json_invalide")
            else:
                at_site = [x for x in ctx.hives.values() if x["site_code"] == parts[1]]
                if s.get("nb_ruches") != len(at_site) or \
                        s.get("nb_actives") != sum(1 for x in at_site if to_bool(x["actif"])):
                    e.append("synthese_incoherente_avec_postgresql")
        elif prefix == "session":
            u = ctx.users.get(value.get("user")) if isinstance(value, dict) else None
            if u is None:
                e.append("utilisateur_inconnu")
            else:
                iat, exp = value.get("iat"), value.get("exp")
                if value.get("jti") != parts[1]:
                    e.append("jti_different_de_la_cle")
                if value.get("role") != u["role"]:
                    e.append("role_different_de_postgresql")
                if not (is_num(iat) and is_num(exp) and exp > iat):
                    e.append("jeton_dates_invalides")
                elif ttl > exp - iat:
                    e.append("ttl_superieur_a_la_duree_du_jeton")
        elif prefix == "echecs":
            n = to_int(value)
            if parts[1] not in ctx.users:
                e.append("utilisateur_inconnu")
            if n is None or not (1 <= n <= rr["echecs_max"]):
                e.append("compteur_hors_limite")
        elif prefix == "debit":
            n = to_int(value)
            if n is None or not (1 <= n <= rr["debit_max_par_minute"]):
                e.append("compteur_hors_limite")
        elif prefix == "alertes":
            if parts[1] not in ctx.ref_sites:
                e.append("site_inconnu")
            elif not isinstance(value, list):
                e.append("valeur_invalide")
            else:
                good = []
                for raw in value:
                    try:
                        m = json.loads(raw)
                        ok = (m["ruche"] in ctx.hives and ctx.hives[m["ruche"]]["site_code"] == parts[1]
                              and m["site"] == parts[1] and m["niveau"] == "critique" and parse_dt(m["date"]))
                    except (TypeError, KeyError, json.JSONDecodeError):
                        ok = False
                    if ok:
                        good.append(raw)
                    else:
                        r.regles["alerte_invalide"] += 1
                        r.rejected.append({"fichier": r.nom, "ligne": ligne, "regles": ["alerte_invalide"], "extrait": raw})
                if not good:
                    e.append("aucune_alerte_valide")
                cleaned = {**d, "value": good}
        if e:
            r.ko(ligne, e, d)
        else:
            seen.add(key)
            r.ok(w)
            valid.append(cleaned)
    return {"keys.jsonl": r}, valid

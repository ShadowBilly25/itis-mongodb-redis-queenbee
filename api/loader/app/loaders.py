"""Chargement des lignes valides dans MongoDB, Redis et PostgreSQL (idempotent).

Choix assumés :
  - hives et inspections : upsert (relancer le chargement ne duplique rien) ;
  - measures : insertion en bloc seulement si la collection est vide (« replace » la recrée),
    car un upsert sur 115 000 mesures exigerait un index sur (ruche_id, date) que les étudiants
    doivent justifier eux-mêmes au jour 1 (J1-07). Les doublons sont déjà écartés par la validation ;
  - les index de requête requis par les routes et l'intégrité sont installés avec les validateurs.
"""
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import redis
from psycopg import sql
from pymongo import ReplaceOne, UpdateOne
from pymongo.errors import OperationFailure

UTC = timezone.utc
BATCH = 5000
REDIS_PREFIXES = ("ruche:", "risque:", "file:", "synthese:", "generation:", "verrou:",
                  "session:", "echecs:", "debit:", "alertes:")


def to_dt(v: str) -> datetime:
    return datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def apply_mongodb_validators(db) -> dict:
    """Installe les validations MongoDB pour les mesures et inspections (J2-03)."""
    validators = {
        "measures": {
            "$jsonSchema": {
                "bsonType": "object",
                "required": ["ruche_id", "date", "temperature", "humidite", "poids_kg"],
                "properties": {
                    "ruche_id": {"bsonType": "string", "minLength": 1},
                    "date": {"bsonType": "date"},
                    "temperature": {"bsonType": ["double", "int", "long", "decimal"]},
                    "humidite": {"bsonType": ["double", "int", "long", "decimal"],
                                 "minimum": 0, "maximum": 100},
                    "poids_kg": {"bsonType": ["double", "int", "long", "decimal"],
                                 "minimum": 0, "exclusiveMinimum": True},
                },
            }
        },
        "inspections": {
            "$jsonSchema": {
                "bsonType": "object",
                "required": ["_id", "ruche_id", "date", "etat", "observations", "version", "trace"],
                "properties": {
                    "_id": {"bsonType": "string", "pattern": "^[0-9a-fA-F-]{36}$"},
                    "client_id": {"bsonType": "string", "pattern": "^[0-9a-fA-F-]{36}$"},
                    "ruche_id": {"bsonType": "string", "minLength": 1},
                    "date": {"bsonType": "date"},
                    "etat": {"enum": ["bon", "moyen", "alerte", "critique"]},
                    "observations": {"bsonType": "array", "minItems": 1,
                                     "items": {"bsonType": "object", "required": ["type"],
                                               "properties": {
                                                   "type": {"enum": ["couvain", "varroa", "note"]},
                                                   "niveau": {"bsonType": ["int", "long"], "minimum": 0, "maximum": 5},
                                                   "etat": {"bsonType": "string"},
                                                   "texte": {"bsonType": "string"},
                                                   "photos": {"bsonType": "array", "items": {"bsonType": "string"}},
                                               }}},
                    "version": {"bsonType": ["int", "long"], "minimum": 1},
                    "trace": {"bsonType": "object",
                              "required": ["auteur", "cree_le", "modifie_le", "origine"],
                              "properties": {
                                  "auteur": {"bsonType": "string", "minLength": 1},
                                  "cree_le": {"bsonType": "date"},
                                  "modifie_le": {"bsonType": "date"},
                                  "origine": {"bsonType": "string", "minLength": 1},
                              }},
                },
            }
        },
    }
    results = {}
    existing = set(db.list_collection_names())
    for collection, validator in validators.items():
        if collection not in existing:
            db.create_collection(collection)
        db.command({"collMod": collection, "validator": validator,
                    "validationLevel": "moderate", "validationAction": "error"})
        results[collection] = {"validationLevel": "moderate", "validationAction": "error"}
    return results


# ------------------------------------------------------------------ MongoDB
def load_mongodb(client, db_name: str, valid: dict, reset: bool, ro_user: str, ro_password: str) -> dict:
    db = client[db_name]
    out = {}
    if reset:
        for name in ("hives", "inspections", "measures"):
            db.drop_collection(name)
        out["reset"] = True

    out["validateurs"] = apply_mongodb_validators(db)
    db.hives.create_index("code", unique=True, name="uniq_code")
    db.hives.create_index([("position", "2dsphere")], name="position_2dsphere")
    ops = [UpdateOne({"code": d["code"]}, {"$set": d}, upsert=True) for d in valid["hives"]]
    r = db.hives.bulk_write(ops, ordered=False) if ops else None
    out["hives"] = {"upserts": (r.upserted_count + r.modified_count) if r else 0, "total": db.hives.count_documents({})}

    ops = []
    db.inspections.create_index("client_id", unique=True,
                                partialFilterExpression={"client_id": {"$type": "string"}},
                                name="uniq_client_id")
    db.inspections.create_index([("date", -1), ("_id", -1)], name="date_id_desc")
    db.inspections.create_index([("ruche_id", 1), ("date", -1), ("_id", -1)],
                                name="hive_date_id_desc")
    db.inspections.create_index([("observations.texte", "text")], name="observations.texte_text")
    for d in valid["inspections"]:
        doc = dict(d)
        doc["date"] = to_dt(doc["date"])
        doc["trace"] = {**doc["trace"], "cree_le": to_dt(doc["trace"]["cree_le"]),
                        "modifie_le": to_dt(doc["trace"]["modifie_le"])}
        ops.append(ReplaceOne({"_id": doc["_id"]}, doc, upsert=True))
    r = db.inspections.bulk_write(ops, ordered=False) if ops else None
    out["inspections"] = {"upserts": (r.upserted_count + r.modified_count) if r else 0,
                          "total": db.inspections.count_documents({}),
                          "index_pagination": "date_id_desc", "index_idempotence": "uniq_client_id (partiel)"}

    db.measures.create_index([("ruche_id", 1), ("date", -1)], name="ruche_id_1_date_-1")
    existing = db.measures.estimated_document_count()
    if existing:
        out["measures"] = {"insere": 0, "total": existing,
                           "note": "collection déjà remplie : rien n'est réinséré (utiliser reset=true pour repartir de zéro)"}
    else:
        n = 0
        for i in range(0, len(valid["measures"]), BATCH):
            batch = [{**m, "date": to_dt(m["date"])} for m in valid["measures"][i:i + BATCH]]
            db.measures.insert_many(batch, ordered=False)
            n += len(batch)
        out["measures"] = {"insere": n, "total": db.measures.count_documents({})}

    out["compte_lecture_seule"] = _mongo_ro_user(db, ro_user, ro_password, db_name)
    return out


def _mongo_ro_user(db, user: str, password: str, db_name: str) -> str:
    if not password:
        return "non créé (MONGO_RO_PASSWORD vide)"
    roles = [{"role": "read", "db": db_name}]
    try:
        try:
            db.command("createUser", user, pwd=password, roles=roles)
            return f"{user} créé (rôle read sur {db_name})"
        except OperationFailure as e:
            if e.code != 51003:  # l'utilisateur existe déjà
                raise
            db.command("updateUser", user, pwd=password, roles=roles)
            return f"{user} mis à jour (rôle read sur {db_name})"
    except Exception as e:  # noqa: BLE001 - signalé dans le rapport, jamais bloquant
        return f"non créé : {type(e).__name__}: {str(e)[:120]}"


# ------------------------------------------------------------------ Redis
def load_redis(r, valid: list, reset: bool, tester_user: str, tester_password: str,
               api_user: str = "api", api_password: str = "") -> dict:
    out = {"cles": 0, "par_type": {}}
    if reset:
        n = 0
        for prefix in REDIS_PREFIXES:
            for k in r.scan_iter(match=prefix + "*", count=1000):
                r.delete(k)
                n += 1
        out["supprimees_avant"] = n
    pipe = r.pipeline(transaction=False)
    cache_templates = 0
    for rec in valid:
        key, typ, value, ttl = rec["key"], rec["type"], rec["value"], rec.get("ttl")
        if key.startswith("synthese:"):
            cache_templates += 1
            continue
        pipe.delete(key)
        if typ == "string":
            pipe.set(key, str(value))
        elif typ == "hash":
            pipe.hset(key, mapping={k: str(v) for k, v in value.items()})
        elif typ == "list":
            if value:
                pipe.rpush(key, *[str(x) for x in value])
        elif typ == "zset":
            pipe.zadd(key, {m: float(s) for m, s in value})
        elif typ == "set":
            pipe.sadd(key, *[str(x) for x in value])
        if ttl:
            pipe.expire(key, int(ttl))
        out["cles"] += 1
        out["par_type"][typ] = out["par_type"].get(typ, 0) + 1
        if out["cles"] % 500 == 0:
            pipe.execute()
            out["cache_aside"] = {"precalculs_ignores": cache_templates, "initialement_vide": True}
    pipe.execute()
    if tester_password:
        _set_redis_acl(r, tester_user, tester_password, [
            "~*", "&*", "+@read", "+@pubsub", "+ping", "+info", "+dbsize", "+scan", "+type", "+ttl", "+pttl",
            "+client|setname", "+client|setinfo",
        ])
        out["compte_lecture_seule"] = f"{tester_user} créé (lecture + publication/abonnement)"
    else:
        out["compte_lecture_seule"] = "non créé (REDIS_TESTER_PASSWORD vide)"
    if api_password:
        _set_redis_acl(r, api_user, api_password, [
            "~synthese:*", "~generation:*", "~session:*", "~echecs:*", "~debit:*", "~verrou:*", "~alertes:*",
            "&alertes:*", "+ping", "+get", "+set", "+del", "+ttl", "+pttl", "+info", "+dbsize", "+scan",
            "+type", "+hset", "+hgetall", "+zrevrange", "+zcard", "+lrange", "+publish", "+eval", "+zremrangebyscore",
            "+zrange", "+zadd", "+expire", "+incr", "+client|setname", "+client|setinfo",
        ])
        out["compte_api"] = f"{api_user} créé (écriture limitée aux clés cache/session/compteurs/alertes)"
    else:
        out["compte_api"] = "non créé (REDIS_API_PASSWORD vide)"
    return out


def _set_redis_acl(r, user: str, password: str, permissions: list):
    base = ["ACL", "SETUSER", user, "reset", "on", ">" + password, "-@all", *permissions]
    try:
        r.execute_command(*base)
    except redis.exceptions.ResponseError as exc:
        # Redis before 7.2 does not know CLIENT SETINFO; retry only without that optional permission.
        if "+client|setinfo" not in permissions or "unknown command" not in str(exc).lower():
            raise
        r.execute_command(*[arg for arg in base if arg != "+client|setinfo"])


# ------------------------------------------------------------------ PostgreSQL
TABLES = [  # ordre des clés étrangères
    ("pays", "code", ["code", "nom", "indicatif", "devise"]),
    ("sites", "code", ["code", "nom", "pays", "latitude", "longitude"]),
    ("cooperatives", "id", ["id", "nom", "site_code", "cree_le"]),
    ("utilisateurs", "code", ["code", "nom", "prenom", "email", "telephone", "role", "cooperative_id", "site_code",
                              "pays", "actif", "consentement_donnees", "consentement_le", "cree_le"]),
    ("ruches", "code", ["code", "site_code", "cooperative_id", "apiculteur", "espece", "type_ruche", "actif",
                        "latitude", "longitude", "installee_le"]),
    ("recoltes", "id", ["id", "ruche_code", "cooperative_id", "date_recolte", "quantite_kg", "type_miel",
                        "humidite_pct", "prix_fcfa_kg", "devise"]),
]


def load_postgresql(dsn: str, pg_dir: Path, valid: dict, reset: bool, ro_user: str, ro_password: str,
                    db_name: str) -> dict:
    out = {}
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute((pg_dir / "schema.sql").read_text(encoding="utf-8"))
            if reset:
                cur.execute("TRUNCATE recoltes, ruches, utilisateurs, cooperatives, sites, pays CASCADE")
                out["reset"] = True
            for table, pk, cols in TABLES:
                rows = [[(v if v != "" else None) for v in (row[c] for c in cols)] for row in valid[table]]
                if rows:
                    upd = [c for c in cols if c != pk]
                    query = sql.SQL("INSERT INTO {t} ({c}) VALUES ({p}) ON CONFLICT ({pk}) DO UPDATE SET {u}").format(
                        t=sql.Identifier(table), c=sql.SQL(", ").join(map(sql.Identifier, cols)),
                        p=sql.SQL(", ").join(sql.Placeholder() * len(cols)), pk=sql.Identifier(pk),
                        u=sql.SQL(", ").join(sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in upd))
                    cur.executemany(query, rows)
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
                out[table] = {"envoyees": len(rows), "total": cur.fetchone()[0]}
        conn.commit()

    out["postgis"] = _postgis(dsn, pg_dir)
    out["compte_lecture_seule"] = _postgres_ro(dsn, ro_user, ro_password, db_name)
    return out


def _postgis(dsn: str, pg_dir: Path) -> str:
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute((pg_dir / "schema_postgis.sql").read_text(encoding="utf-8"))
        return "actif (colonnes position et index GiST créés)"
    except psycopg.Error as e:
        return f"indisponible, ignoré : {str(e).splitlines()[0][:120]}"


def _postgres_ro(dsn: str, user: str, password: str, db_name: str) -> str:
    if not password:
        return "non créé (POSTGRES_RO_PASSWORD vide)"
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,)).fetchone()
            verb = "ALTER" if exists else "CREATE"
            conn.execute(sql.SQL(verb + " ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(user), sql.Literal(password)))
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db_name), sql.Identifier(user)))
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(user)))
            conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(sql.Identifier(user)))
            # Minimisation des données (gouvernance, axe 7) : ni nom, ni prénom, ni e-mail, ni téléphone
            conn.execute(sql.SQL("REVOKE SELECT ON utilisateurs FROM {}").format(sql.Identifier(user)))
            conn.execute(sql.SQL(
                "GRANT SELECT (code, role, cooperative_id, site_code, pays, actif, consentement_donnees, "
                "consentement_le, cree_le) ON utilisateurs TO {}").format(sql.Identifier(user)))
        return f"{user} {'mis à jour' if exists else 'créé'} (SELECT uniquement, colonnes personnelles de utilisateurs exclues)"
    except psycopg.Error as e:
        return f"non créé : {str(e).splitlines()[0][:120]}"

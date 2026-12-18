"""Test d'intégration de l'API de chargement contre de vrais Redis et PostgreSQL.

MongoDB est simulé par mongomock (aucun mongod nécessaire) : ce test ne remplace pas un
`docker compose up`, il vérifie la logique de chargement. Variables attendues :
  PGPORT, REDIS_PORT, REDIS_PASSWORD, DATA_DIR (jeu généré)
"""
import json
import os
import sys
from pathlib import Path

import mongomock
from mongomock.database import Database

ROOT = Path(__file__).resolve().parents[1]
os.environ.update({
    "AUTO_LOAD": "false", "ONLINE_CHECKS": "false", "NOW_OVERRIDE": "2026-12-17T12:00:00Z",
    "REFERENCE_FILE": str(ROOT / "reference" / "reference.json"),
    "REDIS_HOST": "127.0.0.1", "POSTGRES_HOST": "127.0.0.1", "WAIT_DATABASES_SECONDS": "10",
    "POSTGRES_PORT": os.environ["PGPORT"], "REDIS_PORT": os.environ["REDIS_PORT"],
    "POSTGRES_PASSWORD": "pgpw", "POSTGRES_RO_PASSWORD": "ropw", "REDIS_TESTER_PASSWORD": "testerpw",
    "MONGO_RO_PASSWORD": "mongoro",
})
sys.path.insert(0, str(ROOT / "api" / "loader" / "app"))

import pipeline  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402

from types import SimpleNamespace  # noqa: E402
from pymongo import ReplaceOne, UpdateOne  # noqa: E402


def _bulk_write(self, requests, ordered=True, **kw):
    """mongomock ne sait pas encore exécuter les opérations de pymongo >= 4.10 : on les rejoue une à une."""
    up = mod = 0
    for op in requests:
        if isinstance(op, UpdateOne):
            res = self.update_one(op._filter, op._doc, upsert=op._upsert)
        else:
            res = self.replace_one(op._filter, op._doc, upsert=op._upsert)
        up += 1 if res.upserted_id is not None else 0
        mod += res.modified_count
    return SimpleNamespace(upserted_count=up, modified_count=mod)


mongomock.collection.Collection.bulk_write = _bulk_write
_database_command = Database.command


def _command(self, command, *args, **kwargs):
    if isinstance(command, dict) and command.get("collMod"):
        return {"ok": 1}
    return _database_command(self, command, *args, **kwargs)


Database.command = _command
mongo = mongomock.MongoClient(tz_aware=True)
pipeline.mongo_client = lambda **kw: mongo

c = TestClient(main.app)
assert c.get("/ready").status_code == 503
print("inspect :", c.get("/inspect").json()["conforme_structure"])

r = c.post("/validate")
assert r.status_code == 200, r.text
v = r.json()
print("validate:", json.dumps(v["synthese"]))
assert c.get("/ready").status_code == 503  # valider ne charge pas

for attempt in (1, 2):  # deux chargements : le second doit être idempotent
    r = c.post("/load")
    assert r.status_code == 200, r.text
    ch = r.json()["chargement"]
    print(f"load #{attempt}:", json.dumps({k: ch[k] for k in ("mongodb",)}, default=str)[:400])
    print("   pg :", {t: ch["postgresql"][t]["total"] for t in ("sites", "cooperatives", "utilisateurs", "ruches", "recoltes")},
          "| postgis:", ch["postgresql"]["postgis"][:40], "| ro:", ch["postgresql"]["compte_lecture_seule"])
    print("   rd :", ch["redis"]["cles"], ch["redis"]["par_type"], "|", ch["redis"]["compte_lecture_seule"][:50])

assert c.get("/ready").status_code == 200
db = mongo["queenbee"]
assert db.hives.count_documents({}) == 400 - 8, db.hives.count_documents({})  # 8 défauts volontaires
assert db.measures.count_documents({}) == 115200  # le jeu valide conserve le volume cible malgré les défauts injectés
assert db.inspections.count_documents({}) > 800
print("mongo   :", {n: db[n].count_documents({}) for n in ("hives", "inspections", "measures")})

rej = c.get("/rejets/mongodb", params={"regle": "doublon_ruche_date"}).json()
print("rejets doublon:", rej["affiches"])
print("rapport:", list(c.get("/report").json().keys()))

import redis  # noqa: E402
t = redis.Redis(port=int(os.environ["REDIS_PORT"]), username="tester", password="testerpw", decode_responses=True)
assert t.hgetall("ruche:RU-0001:etat")["actif"] in ("0", "1")
for cmd in (("SET", "x", "1"), ("DEL", "ruche:RU-0001:etat"), ("FLUSHALL",), ("CONFIG", "GET", "*")):
    try:
        t.execute_command(*cmd)
        raise SystemExit(f"FAIL : tester a pu exécuter {cmd[0]}")
    except redis.exceptions.NoPermissionError:
        pass
assert t.publish("alertes:Dakar-01", "test") == 0
print("ACL tester : lecture OK, écriture/FLUSHALL/CONFIG refusés, PUBLISH autorisé")
import psycopg  # noqa: E402
with psycopg.connect(host="127.0.0.1", port=int(os.environ["PGPORT"]), dbname="queenbee", user="queenbee_ro", password="ropw") as cx:
    cx.execute("SELECT count(*) FROM ruches")
    try:
        cx.execute("DELETE FROM ruches")
        raise SystemExit("FAIL : queenbee_ro a pu supprimer")
    except psycopg.errors.InsufficientPrivilege:
        cx.rollback()
    for col in ("email", "telephone", "nom"):
        try:
            cx.execute(f"SELECT {col} FROM utilisateurs")
            raise SystemExit(f"FAIL : queenbee_ro lit utilisateurs.{col}")
        except psycopg.errors.InsufficientPrivilege:
            cx.rollback()
    cx.execute("SELECT code, role FROM utilisateurs LIMIT 1")
print("PostgreSQL queenbee_ro : SELECT OK, DELETE refusé, colonnes personnelles illisibles")
print("OK")

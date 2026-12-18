"""Test de l'API d'affichage contre de vrais Redis/PostgreSQL (MongoDB simulé par mongomock).
Prérequis : integration_local.py déjà exécuté (données chargées). Variables : PGPORT, REDIS_PORT."""
import json, os, sys
from pathlib import Path
import mongomock

ROOT = Path(__file__).resolve().parents[1]
os.environ.update({"REDIS_HOST": "127.0.0.1", "POSTGRES_HOST": "127.0.0.1",
    "POSTGRES_PORT": os.environ["PGPORT"], "REDIS_PORT": os.environ["REDIS_PORT"],
    "POSTGRES_RO_PASSWORD": "ropw", "REDIS_TESTER_PASSWORD": "testerpw"})
sys.path.insert(0, str(ROOT / "api" / "app"))
import db  # noqa
mdb = mongomock.MongoClient()["queenbee"]
D = Path(os.environ.get("DATA_DIR", "/tmp/qb-data")) / "mongodb"
for name in ("hives", "inspections"):
    docs = [json.loads(l) for l in open(D / f"{name}.jsonl")]
    mdb[name].insert_many(docs[:2000])
db.mongo = lambda: mdb
from fastapi.testclient import TestClient  # noqa
import main  # noqa
c = TestClient(main.app)
bad = 0
def ok(label, r, expect=200):
    global bad
    flag = "OK " if r.status_code == expect else "KO "
    if flag == "KO ": bad += 1
    print(f"{flag}{r.status_code} {label}" + ("" if flag == "OK " else " -> " + r.text[:200]))
for u in ["/", "/health", "/overview", "/postgres/tables", "/postgres/sites", "/postgres/utilisateurs",
          "/postgres/ruches?limit=3", "/postgres/ruches-proches?lat=14.69&lon=-17.44&rayon_km=20",
          "/postgres/recoltes/stats", "/redis/info", "/redis/cles?motif=ruche:*&limite=5",
          "/redis/ruche/RU-0001", "/redis/classement-risque", "/redis/synthese/Dakar-01",
          "/redis/synthese/Dakar-01", "/redis/alertes/Dakar-01",
          "/mongo/collections", "/mongo/hives?limit=2", "/mongo/hives/RU-0001"]:
    ok(u, c.get(u))
r = c.get("/redis/cles?limite=1"); k = r.json()
print("  sample cles:", str(k)[:150])
ok("redis cmd chaîne refusée", c.post("/redis/commande", json={"commande": "DBSIZE"}), 400)
ok("redis pubsub", c.post("/redis/pubsub/demo"))
ok("redis cmd GET-like", c.post("/redis/commande", json={"commande": ["DBSIZE"]}))
for cmd in ("FLUSHALL", "SET a b", "DEL x", "CONFIG GET *"):
    ok("refus redis " + cmd, c.post("/redis/commande", json={"commande": cmd}), 400)
ok("sql select", c.post("/postgres/requete", json={"sql": "SELECT count(*) FROM ruches"}))
for q in ("DELETE FROM ruches", "SELECT 1; DROP TABLE ruches", "SELECT email FROM utilisateurs"):
    r = c.post("/postgres/requete", json={"sql": q}); print(r.status_code, q, r.text[:100])
    if r.status_code == 200: bad += 1; print("KO accepté")
for body in ({"collection": "hives", "filter": {"$where": "1"}}, {"collection": "system.users", "filter": {}}):
    r = c.post("/mongo/find", json=body); print(r.status_code, body, r.text[:100])
    if r.status_code == 200: bad += 1; print("KO accepté")
r = c.post("/mongo/aggregate", json={"collection": "hives", "pipeline": [{"$out": "x"}]}); print(r.status_code, "$out", r.text[:80])
if r.status_code == 200: bad += 1
print("ECHECS:", bad)
sys.exit(1 if bad else 0)

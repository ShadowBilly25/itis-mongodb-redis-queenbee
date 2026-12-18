"""Commandes d'affichage Redis : structures, TTL, cache, classement, publication/abonnement."""
import json
import hashlib
import hmac
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from threading import Lock

import redis as redis_lib
from fastapi import APIRouter, Body, HTTPException, Query

import safety
from db import mongo, rds, rds_api
from pymongo.errors import PyMongoError

router = APIRouter(prefix="/redis", tags=["Redis"])
CACHE_MONGO_QUERIES = 0
CACHE_COUNTER_LOCK = Lock()
LOCK_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""
COMMIT_CACHE = """
local generation = redis.call('get', KEYS[1]) or '0'
if generation ~= ARGV[1] then return 0 end
redis.call('set', KEYS[2], ARGV[2], 'EX', ARGV[3])
return 1
"""
INCREMENT_FAILURE = """
local n = redis.call('incr', KEYS[1])
if n == 1 then redis.call('expire', KEYS[1], ARGV[1]) end
return n
"""


def run(fn):
    try:
        return fn()
    except redis_lib.exceptions.NoPermissionError as e:
        raise HTTPException(403, f"Refusé par l'ACL Redis du compte de test : {e}")
    except redis_lib.exceptions.RedisError as e:
        raise HTTPException(503, f"Redis : {str(e)[:200]}")


def ttl_note(ttl: int) -> str:
    return {-1: "pas d'expiration", -2: "la clé n'existe pas"}.get(ttl, f"expire dans {ttl} s")


@router.get("/info", summary="INFO + DBSIZE : version, mémoire, clients, nombre de clés")
def info():
    def go():
        r = rds()
        i = r.info()
        with CACHE_COUNTER_LOCK:
            mongo_queries = CACHE_MONGO_QUERIES
        return {"version": i.get("redis_version"), "memoire": i.get("used_memory_human"),
                "clients_connectes": i.get("connected_clients"), "cles": r.dbsize(),
                "succes_cache_hits": i.get("keyspace_hits"), "echecs_cache_misses": i.get("keyspace_misses"),
                "keyspace": r.info("keyspace"), "requêtes_mongo_cache_depuis_demarrage": mongo_queries}
    return run(go)


@router.get("/cles", summary="SCAN : liste des clés (jamais KEYS) avec type et durée de vie")
def keys(motif: str = Query("*", description="ex. ruche:*, session:*, synthese:*"),
         limite: int = Query(30, ge=1, le=200)):
    def go():
        r = rds()
        found, cursor = [], 0
        for _ in range(200):
            cursor, batch = r.scan(cursor=cursor, match=motif, count=500)
            found.extend(batch)
            if cursor == 0 or len(found) >= limite:
                break
        found = sorted(set(found))[:limite]
        pipe = r.pipeline(transaction=False)  # sans MULTI : le compte de test n'a pas ce droit
        for k in found:
            pipe.type(k)
            pipe.ttl(k)
        res = pipe.execute()
        return {"motif": motif, "affichees": len(found),
                "cles": [{"cle": k, "type": res[2 * i], "ttl": res[2 * i + 1]} for i, k in enumerate(found)]}
    return run(go)


@router.get("/cle/{cle:path}", summary="Affiche une clé selon son type (GET, HGETALL, LRANGE, ZRANGE...)")
def key(cle: str):
    def go():
        r = rds()
        t = r.type(cle)
        if t == "none":
            raise HTTPException(404, f"Clé absente : {cle} (jamais écrite ou expirée)")
        value = {"string": lambda: r.get(cle), "hash": lambda: r.hgetall(cle),
                 "list": lambda: r.lrange(cle, 0, 99),
                 "zset": lambda: [{"membre": m, "score": s} for m, s in r.zrevrange(cle, 0, 99, withscores=True)],
                 "set": lambda: sorted(r.smembers(cle))}[t]()
        ttl = r.ttl(cle)
        res = {"cle": cle, "type": t, "ttl_secondes": ttl, "ttl": ttl_note(ttl), "valeur": value}
        if t == "string":
            try:
                res["valeur_json"] = json.loads(value)
            except (TypeError, json.JSONDecodeError):
                pass
        return res
    return run(go)


@router.get("/ruche/{code}", summary="HGETALL : dernier état d'une ruche")
def hive_state(code: str):
    return key(f"ruche:{code}:etat")


@router.get("/classement-risque", summary="ZREVRANGE : les ruches les plus à risque")
def ranking(top: int = Query(10, ge=1, le=100)):
    def go():
        r = rds()
        return {"total": r.zcard("risque:ruches"),
                "classement": [{"rang": i + 1, "ruche": m, "score": s}
                               for i, (m, s) in enumerate(r.zrevrange("risque:ruches", 0, top - 1, withscores=True))]}
    return run(go)


@router.get("/synthese/{site}", summary="Cache-aside : synthèse d'un site (succès ou échec de cache)")
def summary(site: str):
    global CACHE_MONGO_QUERIES
    r = rds_api()
    cache_key, lock_key = f"synthese:{site}", f"verrou:synthese:{site}"
    generation_key = f"generation:synthese:{site}"
    try:
        raw = r.get(cache_key)
        if raw is not None:
            return {"cache": "SUCCES (hit)", "ttl_secondes": r.ttl(cache_key), "synthese": json.loads(raw)}

        owner = str(uuid.uuid4())
        acquired = r.set(lock_key, owner, nx=True, ex=10)
        if not acquired:
            for _ in range(20):
                time.sleep(0.05)
                raw = r.get(cache_key)
                if raw is not None:
                    return {"cache": "SUCCES (hit après attente)", "ttl_secondes": r.ttl(cache_key),
                            "synthese": json.loads(raw)}
            raise HTTPException(503, "Calcul du cache déjà en cours; réessayez dans un instant")
        try:
            raw = r.get(cache_key)
            if raw is not None:
                return {"cache": "SUCCES (hit après verrou)", "ttl_secondes": r.ttl(cache_key),
                        "synthese": json.loads(raw)}
            generation = r.get(generation_key) or "0"
            summary_doc = _compute_site_summary(site)
            encoded = json.dumps(summary_doc, ensure_ascii=False, separators=(",", ":"))
            ttl = 300 + secrets.randbelow(121)
            committed = r.eval(COMMIT_CACHE, 2, generation_key, cache_key, generation, encoded, ttl)
            if not committed:
                raise HTTPException(503, "Une inspection a changé pendant le calcul du cache; réessayez")
            return {"cache": "ECHEC (miss)", "ttl_secondes": ttl, "synthese": summary_doc}
        finally:
            r.eval(LOCK_RELEASE, 1, lock_key, owner)
    except HTTPException:
        raise
    except redis_lib.exceptions.RedisError as exc:
        raise HTTPException(503, f"Redis indisponible : {str(exc)[:200]}")
    except PyMongoError as exc:
        raise HTTPException(503, f"MongoDB indisponible : {str(exc)[:200]}")


def _compute_site_summary(site):
    global CACHE_MONGO_QUERIES
    db = mongo()
    with CACHE_COUNTER_LOCK:
        CACHE_MONGO_QUERIES += 1
    hives = list(db.hives.find({"site": site}, {"_id": 0, "code": 1, "actif": 1}))
    if not hives:
        raise HTTPException(404, f"Site inconnu ou sans ruches : {site}")
    active = [h["code"] for h in hives if h.get("actif")]
    latest = {}
    if active:
        pipeline = [
            {"$match": {"ruche_id": {"$in": active}}},
            {"$sort": {"ruche_id": 1, "date": -1}},
            {"$group": {"_id": "$ruche_id", "temperature": {"$first": "$temperature"},
                        "humidite": {"$first": "$humidite"}, "poids_kg": {"$first": "$poids_kg"}}},
        ]
        with CACHE_COUNTER_LOCK:
            CACHE_MONGO_QUERIES += 1
        latest = {row["_id"]: row for row in db.measures.aggregate(pipeline, maxTimeMS=8000)}

    def average(key):
        values = [latest[code][key] for code in active if code in latest]
        return round(sum(values) / len(values), 2) if values else None

    return {"site": site, "nb_ruches": len(hives), "nb_actives": len(active),
            "temperature_moyenne": average("temperature"), "humidite_moyenne": average("humidite"),
            "poids_moyen_kg": average("poids_kg"), "calculee_le": datetime.now(timezone.utc).isoformat()}


@router.post("/sessions", summary="Créer une session avec jti unique et expiration")
def create_session(body: dict = Body(...)):
    user, role = body.get("user"), body.get("role")
    if not isinstance(user, str) or not user or not isinstance(role, str) or not role:
        raise HTTPException(400, "user et role sont requis")
    jti = str(uuid.uuid4())
    ttl_value = body.get("ttl", 3600)
    if not isinstance(ttl_value, int) or isinstance(ttl_value, bool):
        raise HTTPException(400, "ttl doit être un nombre entier de secondes")
    ttl = min(max(ttl_value, 60), 86400)
    now = int(time.time())
    data = {"user": user, "role": role, "jti": jti, "iat": now, "exp": now + ttl}
    try:
        r = rds_api()
        r.hset(f"session:{jti}", mapping={key: str(value) for key, value in data.items()})
        r.expire(f"session:{jti}", ttl)
    except redis_lib.exceptions.RedisError as exc:
        raise HTTPException(503, f"Redis indisponible : {str(exc)[:200]}")
    return {"jti": jti, "session": data, "ttl_secondes": ttl}


@router.get("/sessions/{jti}", summary="Vérifier qu'une session jti existe et n'est pas révoquée")
def get_session(jti: str):
    try:
        jti = str(uuid.UUID(jti))
        r = rds_api()
        value = r.hgetall(f"session:{jti}")
    except ValueError:
        raise HTTPException(400, "jti doit être un UUID")
    except redis_lib.exceptions.RedisError as exc:
        raise HTTPException(503, f"Redis indisponible : {str(exc)[:200]}")
    if not value:
        raise HTTPException(401, "Session absente, expirée ou révoquée")
    session = {key: value[key] for key in ("user", "role", "jti")}
    session.update({"iat": int(value["iat"]), "exp": int(value["exp"])})
    return {"session": session, "ttl_secondes": r.ttl(f"session:{jti}")}


@router.delete("/sessions/{jti}", summary="Révoquer une session par suppression de son jti")
def revoke_session(jti: str):
    try:
        jti = str(uuid.UUID(jti))
        removed = rds_api().delete(f"session:{jti}")
    except ValueError:
        raise HTTPException(400, "jti doit être un UUID")
    except redis_lib.exceptions.RedisError as exc:
        raise HTTPException(503, f"Redis indisponible : {str(exc)[:200]}")
    if not removed:
        raise HTTPException(404, "Session déjà absente, expirée ou révoquée")
    return {"revoquee": True, "jti": jti}


@router.post("/auth/login", summary="Démo de blocage après cinq échecs et remise à zéro après succès")
def login(body: dict = Body(...)):
    expected_user = os.getenv("DEMO_LOGIN_USER", "")
    expected_password = os.getenv("DEMO_LOGIN_PASSWORD", "")
    if not expected_user or not expected_password:
        raise HTTPException(503, "Configurer DEMO_LOGIN_USER et DEMO_LOGIN_PASSWORD dans l'environnement")
    user, password = body.get("user"), body.get("password")
    if not isinstance(user, str) or not isinstance(password, str):
        raise HTTPException(400, "user et password sont requis")
    digest = hashlib.sha256(user.strip().lower().encode()).hexdigest()[:24]
    key = f"echecs:{digest}"
    try:
        r = rds_api()
        ttl = r.ttl(key)
        if ttl > 0 and int(r.get(key) or 0) >= 5:
            raise HTTPException(429, "Compte temporairement bloqué après cinq échecs", headers={"Retry-After": str(ttl)})
        if hmac.compare_digest(user, expected_user) and hmac.compare_digest(password, expected_password):
            r.delete(key)
            jti = str(uuid.uuid4())
            now, lifetime = int(time.time()), 3600
            session = {"user": user, "role": "demo", "jti": jti, "iat": now, "exp": now + lifetime}
            r.hset(f"session:{jti}", mapping={field: str(value) for field, value in session.items()})
            r.expire(f"session:{jti}", lifetime)
            return {"authentifie": True, "session": session}
        attempts = int(r.eval(INCREMENT_FAILURE, 1, key, 900))
        if attempts >= 5:
            raise HTTPException(429, "Compte temporairement bloqué après cinq échecs",
                                headers={"Retry-After": str(r.ttl(key))})
        raise HTTPException(401, f"Identifiants incorrects ({attempts}/5)")
    except HTTPException:
        raise
    except redis_lib.exceptions.RedisError as exc:
        raise HTTPException(503, f"Redis indisponible : {str(exc)[:200]}")


@router.get("/alertes/{site}", summary="LRANGE : alertes récentes d'un site")
def alerts(site: str, n: int = Query(10, ge=1, le=100)):
    def go():
        msgs = rds().lrange(f"alertes:{site}:recentes", 0, n - 1)
        return {"site": site, "alertes": [json.loads(m) for m in msgs]}
    return run(go)


@router.post("/pubsub/demo", summary="Publication/abonnement : un abonné reçoit, puis plus personne n'écoute")
def pubsub_demo(site: str = "Dakar-01"):
    def go():
        r = rds()
        channel = f"alertes:{site}"
        msg = {"ruche": "RU-0001", "site": site, "niveau": "critique", "motif": "démonstration",
               "date": datetime.now(timezone.utc).isoformat()}
        ps = r.pubsub()
        ps.subscribe(channel)
        ps.get_message(timeout=2)  # accusé de réception de l'abonnement
        abonnes = r.publish(channel, json.dumps(msg, ensure_ascii=False))
        recu = None
        for _ in range(5):
            m = ps.get_message(timeout=1)
            if m and m["type"] == "message":
                recu = json.loads(m["data"])
                break
        ps.unsubscribe()
        ps.close()
        apres = r.publish(channel, json.dumps(msg, ensure_ascii=False))
        return {"canal": channel, "abonnes_a_la_publication": abonnes, "message_recu": recu,
                "abonnes_apres_desabonnement": apres,
                "lecon": "Publier sans abonné ne conserve rien : la publication/abonnement n'est pas durable. "
                         "Pour ne perdre aucune alerte, il faut une file durable ou une trace en base."}
    return run(go)


@router.post("/commande", summary="Console Redis (commandes de lecture uniquement)")
def command(body: dict = Body(..., examples=[{"commande": ["HGETALL", "ruche:RU-0001:etat"]}])):
    cmd = body.get("commande")
    name = safety.check_redis(cmd)
    if name == "SCAN" and not any(str(x).upper() == "COUNT" for x in cmd):
        cmd = [*cmd, "COUNT", 200]
    return {"commande": cmd, "resultat": run(lambda: rds().execute_command(*cmd))}

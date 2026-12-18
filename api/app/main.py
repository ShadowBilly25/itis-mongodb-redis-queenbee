"""API applicative QueenBee : inspections MongoDB, services Redis et consultations SQL.

La documentation interactive (Swagger) est sur /docs.
"""
import psycopg
import redis as redis_lib
import hashlib
import hmac
import os
import time
import uuid
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

import mongo_routes
import inspection_routes
import postgres_routes
import redis_routes
from db import mongo, pg, rds, rds_api

app = FastAPI(
    title="QueenBee - API MongoDB et Redis",
    description="API d'inspections et démonstrations MongoDB/Redis, plus commandes de consultation PostgreSQL. "
                "Les consoles SQL et Redis restent limitées à la lecture.",
    version="1.0.0")
app.include_router(mongo_routes.router)
app.include_router(inspection_routes.router)
app.include_router(redis_routes.router)
app.include_router(postgres_routes.router)

RATE_LIMIT_SCRIPT = """
redis.call('zremrangebyscore', KEYS[1], '-inf', ARGV[1] - ARGV[2])
local count = redis.call('zcard', KEYS[1])
if count >= tonumber(ARGV[3]) then
  local oldest = redis.call('zrange', KEYS[1], 0, 0, 'WITHSCORES')
  return {0, oldest[2] or ARGV[1]}
end
redis.call('zadd', KEYS[1], ARGV[1], ARGV[4])
redis.call('expire', KEYS[1], 65)
return {1, count + 1}
"""


@app.middleware("http")
async def apply_rate_limit(request: Request, call_next):
    if request.url.path in {"/health", "/", "/docs", "/openapi.json", "/redoc"}:
        return await call_next(request)
    remote = request.client.host if request.client else "unknown"
    secret = os.getenv("IP_HASH_SECRET", "replace-this-demo-secret").encode()
    digest = hmac.new(secret, remote.encode(), hashlib.sha256).hexdigest()[:24]
    now_ms = int(time.time() * 1000)
    try:
        allowed, count_or_score = rds_api().eval(
            RATE_LIMIT_SCRIPT, 1, f"debit:{digest}", now_ms, 60_000, 60,
            f"{now_ms}:{uuid.uuid4()}")
    except redis_lib.exceptions.RedisError as exc:
        return JSONResponse(status_code=503, content={"detail": f"Limiteur Redis indisponible : {str(exc)[:160]}"})
    if not allowed:
        wait = max(1, int((int(count_or_score) + 60_000 - now_ms + 999) / 1000))
        return JSONResponse(status_code=429, content={"detail": "Limite de 60 requêtes par minute atteinte"},
                             headers={"Retry-After": str(wait)})
    response = await call_next(request)
    response.headers["X-RateLimit-Limit"] = "60"
    response.headers["X-RateLimit-Remaining"] = str(max(0, 60 - int(count_or_score)))
    return response


@app.get("/", tags=["Général"], summary="Guide des routes")
def index():
    return {"documentation": "/docs", "inspections": ["POST /inspections", "GET /inspections/{id}",
            "GET /ruches/{id}/inspections?limit=20&cursor=...", "PUT /inspections/{id}"],
            "mongodb": ["/mongo/collections", "/mongo/hives", "/mongo/mesures/RU-0001/dernieres",
                        "/mongo/mesures/RU-0001/explain", "/mongo/inspections?varroa_min=3",
                        "/mongo/pipelines/rapport-site", "/mongo/pipelines/sans-inspection"],
            "redis": ["/redis/info", "/redis/cles?motif=ruche:*", "/redis/classement-risque",
                      "/redis/synthese/Dakar-01", "/redis/sessions", "/redis/auth/login",
                      "POST /redis/pubsub/demo"],
            "postgresql": ["/postgres/tables", "/postgres/sites", "/postgres/utilisateurs",
                           "/postgres/recoltes/stats", "/postgres/ruches-proches"]}


@app.get("/health", tags=["Général"], summary="Le processus répond")
def health():
    return {"status": "ok"}


@app.get("/overview", tags=["Général"], summary="Les trois bases répondent-elles, et que contiennent-elles ?")
def overview():
    out = {}
    try:
        db = mongo()
        out["mongodb"] = {c: db[c].estimated_document_count() for c in ("hives", "inspections", "measures")}
    except PyMongoError as e:
        out["mongodb"] = {"erreur": str(e)[:150]}
    try:
        out["redis"] = {"cles": rds().dbsize()}
    except redis_lib.exceptions.RedisError as e:
        out["redis"] = {"erreur": str(e)[:150]}
    try:
        with pg() as conn:
            out["postgresql"] = {t: conn.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]
                                 for t in ("sites", "cooperatives", "ruches", "recoltes")}
    except psycopg.Error as e:
        out["postgresql"] = {"erreur": str(e).splitlines()[0][:150]}
    return out

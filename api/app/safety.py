"""Garde-fous des consoles de lecture.

MongoDB reste sans authentification dans ce profil ; ses filtres ne remplacent pas un compte limité.
Redis ACL et PostgreSQL lecture seule apportent les restrictions de commande côté serveur.
"""
import re

from fastapi import HTTPException

MONGO_COLLECTIONS = {"hives", "inspections", "measures"}
MONGO_FORBIDDEN = {"$where", "$function", "$accumulator", "$out", "$merge", "$unionWith",
                   "$currentOp", "$listSessions", "$listLocalSessions", "$collStats", "$indexStats"}
REDIS_READ_ONLY = {"GET", "MGET", "STRLEN", "HGET", "HGETALL", "HKEYS", "HVALS", "HLEN", "HMGET", "HEXISTS",
                   "LRANGE", "LLEN", "LINDEX", "ZRANGE", "ZREVRANGE", "ZRANGEBYSCORE", "ZREVRANGEBYSCORE",
                   "ZSCORE", "ZCARD", "ZRANK", "ZREVRANK", "ZCOUNT", "SMEMBERS", "SCARD", "SISMEMBER", "EXISTS",
                   "TTL", "PTTL", "TYPE", "DBSIZE", "PING", "SCAN", "INFO"}
SQL_START = re.compile(r"^\s*(select|with|explain)\b", re.I)
SQL_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|call|do|"
                           r"vacuum|set|pg_sleep|pg_read_file|pg_ls_dir|lo_import|lo_export|dblink)\b", re.I)


def check_mongo(obj, path="requete"):
    """Refuse récursivement les opérateurs qui exécutent du code ou écrivent."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in MONGO_FORBIDDEN:
                raise HTTPException(400, f"Opérateur interdit dans la console de lecture : {k}")
            check_mongo(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            check_mongo(v, f"{path}[{i}]")


def check_mongo_filter(value):
    """Console find accepts field/value equality only, never raw MongoDB operators."""
    if not isinstance(value, dict):
        raise HTTPException(400, "filter doit être un objet de champs et valeurs")
    for field, expected in value.items():
        if not isinstance(field, str) or not field or field.startswith("$") or "." in field:
            raise HTTPException(400, f"Nom de champ interdit dans le filtre : {field}")
        if isinstance(expected, dict) or (
                isinstance(expected, list) and any(isinstance(item, (dict, list)) for item in expected)):
            raise HTTPException(400, f"Opérateur MongoDB non accepté dans le filtre : {field}")
        if not isinstance(expected, (str, int, float, bool, type(None), list)):
            raise HTTPException(400, f"Valeur de filtre invalide : {field}")


def check_collection(name: str) -> str:
    if name not in MONGO_COLLECTIONS:
        raise HTTPException(400, f"Collection inconnue : {name}. Disponibles : {sorted(MONGO_COLLECTIONS)}")
    return name


def check_redis(cmd: list):
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, (str, int, float)) for x in cmd):
        raise HTTPException(400, "La commande doit être une liste non vide de chaînes, ex. [\"HGETALL\", \"ruche:RU-0001:etat\"]")
    name = str(cmd[0]).upper()
    if name not in REDIS_READ_ONLY:
        raise HTTPException(400, f"Commande non autorisée : {name}. Autorisées : {sorted(REDIS_READ_ONLY)}")
    if name == "INFO" and len(cmd) > 2:
        raise HTTPException(400, "INFO accepte au plus une section")
    return name


def check_sql(query: str) -> str:
    q = query.strip().rstrip(";").strip()
    if ";" in q:
        raise HTTPException(400, "Une seule instruction à la fois")
    if not SQL_START.match(q):
        raise HTTPException(400, "Seules les requêtes SELECT, WITH ou EXPLAIN sont acceptées")
    if SQL_FORBIDDEN.search(q):
        raise HTTPException(400, "Mot-clé non autorisé dans une console de lecture")
    return q

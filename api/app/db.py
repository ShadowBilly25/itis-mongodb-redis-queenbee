"""Connexions de l'API : Redis ACL et PostgreSQL lecture seule; MongoDB sans authentification ici."""
import os
from functools import lru_cache

import psycopg
import redis
from psycopg.rows import dict_row
from pymongo import MongoClient

MONGO_DB = os.getenv("MONGO_DB", "queenbee")


@lru_cache
def mongo():
    client = MongoClient(host=os.getenv("MONGO_HOST", "mongodb"), port=int(os.getenv("MONGO_PORT", "27017")),
                         username=os.getenv("MONGO_RO_USER", "queenbee_ro") if os.getenv("MONGO_RO_PASSWORD") else None,
                         password=os.getenv("MONGO_RO_PASSWORD") or None, authSource=MONGO_DB,
                         serverSelectionTimeoutMS=4000, tz_aware=True)
    return client[MONGO_DB]


@lru_cache
def rds():
    return redis.Redis(host=os.getenv("REDIS_HOST", "redis"), port=int(os.getenv("REDIS_PORT", "6379")),
                       username=os.getenv("REDIS_TESTER_USER", "tester") if os.getenv("REDIS_TESTER_PASSWORD") else None,
                       password=os.getenv("REDIS_TESTER_PASSWORD") or None,
                       decode_responses=True, socket_connect_timeout=4)


@lru_cache
def rds_api():
    return redis.Redis(host=os.getenv("REDIS_HOST", "redis"), port=int(os.getenv("REDIS_PORT", "6379")),
                       username=os.getenv("REDIS_API_USER", "api") if os.getenv("REDIS_API_PASSWORD") else None,
                       password=os.getenv("REDIS_API_PASSWORD") or None,
                       decode_responses=True, socket_connect_timeout=4)


def pg():
    """Connexion PostgreSQL en lecture seule, avec délai maximal par requête."""
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"), port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "queenbee"), user=os.getenv("POSTGRES_RO_USER", "queenbee_ro"),
        password=os.getenv("POSTGRES_RO_PASSWORD"), row_factory=dict_row, connect_timeout=4,
        options="-c default_transaction_read_only=on -c statement_timeout=5000")

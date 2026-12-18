"""Configuration de l'API de chargement, lue dans l'environnement (voir .env.example)."""
import os
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
REFERENCE_FILE = Path(os.getenv("REFERENCE_FILE", "/reference/reference.json"))

MONGO_HOST = os.getenv("MONGO_HOST", "mongodb")
MONGO_PORT = int(os.getenv("MONGO_PORT", "27017"))
MONGO_DB = os.getenv("MONGO_DB", "queenbee")
MONGO_ROOT_USER = os.getenv("MONGO_ROOT_USER", "root")
MONGO_ROOT_PASSWORD = os.getenv("MONGO_ROOT_PASSWORD", "")
MONGO_RO_USER = os.getenv("MONGO_RO_USER", "queenbee_ro")
MONGO_RO_PASSWORD = os.getenv("MONGO_RO_PASSWORD", "")

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
REDIS_LOADER_USER = os.getenv("REDIS_LOADER_USER", "loader")
REDIS_LOADER_PASSWORD = os.getenv("REDIS_LOADER_PASSWORD", "")
REDIS_TESTER_USER = os.getenv("REDIS_TESTER_USER", "tester")
REDIS_TESTER_PASSWORD = os.getenv("REDIS_TESTER_PASSWORD", "")
REDIS_API_USER = os.getenv("REDIS_API_USER", "api")
REDIS_API_PASSWORD = os.getenv("REDIS_API_PASSWORD", "")

POSTGRES_HOST = os.getenv("POSTGRES_HOST", "postgres")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.getenv("POSTGRES_DB", "queenbee")
POSTGRES_USER = os.getenv("POSTGRES_USER", "queenbee")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "")
POSTGRES_RO_USER = os.getenv("POSTGRES_RO_USER", "queenbee_ro")
POSTGRES_RO_PASSWORD = os.getenv("POSTGRES_RO_PASSWORD", "")

AUTO_LOAD = os.getenv("AUTO_LOAD", "true").lower() == "true"
# auto : tente les vérifications en ligne et continue sans elles si le réseau est indisponible
ONLINE_CHECKS = os.getenv("ONLINE_CHECKS", "auto").lower()
WAIT_DATABASES_SECONDS = int(os.getenv("WAIT_DATABASES_SECONDS", "120"))
# Pour les tests : date « maintenant » imposée (ISO 8601). Vide = horloge réelle.
NOW_OVERRIDE = os.getenv("NOW_OVERRIDE", "")

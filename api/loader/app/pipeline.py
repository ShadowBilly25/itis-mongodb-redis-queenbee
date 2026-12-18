"""Orchestration : attente des bases -> inspection -> validation -> chargement -> rapport."""
import json
import threading
import time
import traceback
from datetime import datetime, timezone

import psycopg
import redis
from pymongo import MongoClient

import config
import inspect_data
import loaders
import online
import validators

UTC = timezone.utc
_lock = threading.Lock()
STATE = {"statut": "en_attente", "etape": None, "debut": None, "fin": None, "erreur": None, "rapport": None}


def now() -> datetime:
    if config.NOW_OVERRIDE:
        return datetime.fromisoformat(config.NOW_OVERRIDE.replace("Z", "+00:00"))
    return datetime.now(UTC)


def _set(**kw):
    STATE.update(kw)


def mongo_client(**kw):
    return MongoClient(host=config.MONGO_HOST, port=config.MONGO_PORT, username=(config.MONGO_ROOT_USER if config.MONGO_ROOT_PASSWORD else None),
                       password=config.MONGO_ROOT_PASSWORD or None, authSource="admin",
                       serverSelectionTimeoutMS=3000, tz_aware=True, **kw)


def redis_client():
    user = config.REDIS_LOADER_USER if config.REDIS_LOADER_PASSWORD else None
    password = config.REDIS_LOADER_PASSWORD or config.REDIS_PASSWORD or None
    return redis.Redis(host=config.REDIS_HOST, port=config.REDIS_PORT, username=user, password=password,
                       decode_responses=True, socket_connect_timeout=3)


def pg_dsn():
    return (f"host={config.POSTGRES_HOST} port={config.POSTGRES_PORT} dbname={config.POSTGRES_DB} "
            f"user={config.POSTGRES_USER} password={config.POSTGRES_PASSWORD} connect_timeout=3")


def wait_for_databases(timeout: int):
    """Attend que les trois bases répondent (les healthchecks Docker ne suffisent pas toujours)."""
    deadline = time.time() + timeout
    pending = {"mongodb", "redis", "postgresql"}
    last = {}
    while pending and time.time() < deadline:
        for name in sorted(pending):
            try:
                if name == "mongodb":
                    mongo_client().admin.command("ping")
                elif name == "redis":
                    redis_client().ping()
                else:
                    psycopg.connect(pg_dsn()).close()
                pending.discard(name)
            except Exception as e:  # noqa: BLE001
                last[name] = f"{type(e).__name__}: {str(e)[:100]}"
        if pending:
            time.sleep(2)
    if pending:
        raise RuntimeError(f"Bases injoignables après {timeout}s : { {n: last.get(n) for n in pending} }")


def validate_all(online_mode: str | None = None) -> dict:
    """Valide les trois jeux et écrit les rejets dans data/rejets/. Ne charge rien."""
    ref = json.loads(config.REFERENCE_FILE.read_text(encoding="utf-8"))
    t = now()
    res_pg, valid_pg, ctx = validators.validate_postgresql(ref, config.DATA_DIR / "postgresql", t)
    res_mg, valid_mg = validators.validate_mongodb(ctx, config.DATA_DIR / "mongodb")
    res_rd, valid_rd = validators.validate_redis(ctx, config.DATA_DIR / "redis")
    results = {"postgresql": res_pg, "mongodb": res_mg, "redis": res_rd}

    rej_dir = config.DATA_DIR / "rejets"
    rej_dir.mkdir(parents=True, exist_ok=True)
    for ds, files in results.items():
        with open(rej_dir / f"{ds}_rejets.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for r in files.values():
                for rej in r.rejected:
                    f.write(json.dumps(rej, ensure_ascii=False, default=str) + "\n")

    summary = {ds: {name: r.resume() for name, r in files.items()} for ds, files in results.items()}
    totals = {ds: {"total": sum(x["total"] for x in s.values()), "valides": sum(x["valides"] for x in s.values()),
                   "rejets": sum(x["rejets"] for x in s.values())} for ds, s in summary.items()}
    return {
        "reference": {"version": ref.get("version"), "sources": len(ref.get("sources", []))},
        "synthese": totals, "details": summary,
        "en_ligne": online.run_online_checks(ref, online_mode or config.ONLINE_CHECKS),
        "journal_des_rejets": str(rej_dir),
        "_valid": {"postgresql": valid_pg, "mongodb": valid_mg, "redis": valid_rd},
    }


def run_pipeline(reset: bool = False, online_mode: str | None = None, load: bool = True) -> dict:
    if not _lock.acquire(blocking=False):
        raise RuntimeError("Un chargement est déjà en cours")
    start = time.time()
    _set(statut="en_cours", etape="attente des bases", debut=datetime.now(UTC).isoformat(), fin=None, erreur=None)
    try:
        wait_for_databases(config.WAIT_DATABASES_SECONDS)
        _set(etape="inspection")
        inspection = inspect_data.inspect_all(config.DATA_DIR)
        if not inspection["conforme_structure"]:
            raise RuntimeError("Structure des jeux de données invalide : " + "; ".join(inspection["problemes"]))
        _set(etape="validation")
        validation = validate_all(online_mode)
        valid = validation.pop("_valid")
        report = {"horodatage": datetime.now(UTC).isoformat(), "inspection": {
            ds: {n: {"lignes": f.get("lignes"), "octets": f["octets"]} for n, f in e["fichiers"].items()}
            for ds, e in inspection["jeux"].items()}, "validation": validation}
        if load:
            _set(etape="chargement PostgreSQL")
            pg = loaders.load_postgresql(pg_dsn(), config.DATA_DIR / "postgresql", valid["postgresql"], reset,
                                         config.POSTGRES_RO_USER, config.POSTGRES_RO_PASSWORD, config.POSTGRES_DB)
            _set(etape="chargement MongoDB")
            mg = loaders.load_mongodb(mongo_client(), config.MONGO_DB, valid["mongodb"], reset,
                                      config.MONGO_RO_USER, config.MONGO_RO_PASSWORD)
            _set(etape="chargement Redis")
            rd = loaders.load_redis(redis_client(), valid["redis"], reset, config.REDIS_TESTER_USER,
                                    config.REDIS_TESTER_PASSWORD, config.REDIS_API_USER,
                                    config.REDIS_API_PASSWORD)
            report["chargement"] = {"postgresql": pg, "mongodb": mg, "redis": rd}
        report["duree_s"] = round(time.time() - start, 1)
        (config.DATA_DIR / "rapport_chargement.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        _set(statut="termine" if load else "valide", etape=None, fin=datetime.now(UTC).isoformat(), rapport=report)
        return report
    except Exception as e:  # noqa: BLE001
        _set(statut="erreur", etape=None, fin=datetime.now(UTC).isoformat(),
             erreur=f"{type(e).__name__}: {e}")
        print(traceback.format_exc(), flush=True)
        raise
    finally:
        _lock.release()

"""Consultations MongoDB du TP et démonstration contrôlée du rejet par validateur."""
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pymongo.errors import OperationFailure, PyMongoError

import safety
from db import mongo

router = APIRouter(prefix="/mongo", tags=["MongoDB"])
UTC = timezone.utc


def out(obj):
    return jsonable_encoder(obj, custom_encoder={ObjectId: str})


def stages_of(node, found=None):
    """Noms d'étapes d'un plan d'exécution (COLLSCAN, IXSCAN, FETCH, SORT...)."""
    found = [] if found is None else found
    if isinstance(node, dict):
        if "stage" in node:
            found.append(node["stage"])
        for v in node.values():
            stages_of(v, found)
    elif isinstance(node, list):
        for v in node:
            stages_of(v, found)
    return found


def nested_value(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = nested_value(value, key)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = nested_value(value, key)
            if found is not None:
                return found
    return None


def run(fn):
    try:
        return fn()
    except OperationFailure as e:
        raise HTTPException(400, f"MongoDB a refusé la commande : {e.details.get('errmsg', str(e))[:300] if e.details else str(e)[:300]}")
    except PyMongoError as e:
        raise HTTPException(503, f"MongoDB indisponible : {str(e)[:200]}")


@router.get("/collections", summary="show collections : collections, volumes et index")
def collections():
    def go():
        db = mongo()
        return [{"collection": n, "documents": db[n].estimated_document_count(),
                 "index": [i["name"] for i in db[n].list_indexes()]} for n in sorted(db.list_collection_names())]
    return run(go)


@router.get("/hives", summary="find sur hives avec filtres simples")
def hives(site: str | None = None, actif: bool | None = None, tag: str | None = None,
          limit: int = Query(10, ge=1, le=100)):
    f = {k: v for k, v in {"site": site, "actif": actif, "tags": tag}.items() if v is not None}
    return run(lambda: {"filtre": f, "resultats": out(list(mongo().hives.find(f, {"_id": 0}).limit(limit)))})


@router.get("/hives/{code}", summary="findOne d'une ruche")
def hive(code: str):
    d = run(lambda: mongo().hives.find_one({"code": code}, {"_id": 0}))
    if not d:
        raise HTTPException(404, f"Ruche inconnue : {code}")
    return d


@router.get("/hives-proches", summary="Ruches proches d'un point ($near si l'index 2dsphere existe)")
def proches(lon: float = -4.0083, lat: float = 5.36, km: float = Query(20, gt=0, le=500),
            limit: int = Query(10, ge=1, le=100)):
    def go():
        geo = {"type": "Point", "coordinates": [lon, lat]}
        try:
            res = list(mongo().hives.find({"position": {"$near": {"$geometry": geo, "$maxDistance": km * 1000}}},
                                          {"_id": 0, "code": 1, "site": 1}).limit(limit))
            return {"methode": "$near (index 2dsphere)", "resultats": res}
        except OperationFailure:
            res = list(mongo().hives.find({"position": {"$geoWithin": {"$centerSphere": [[lon, lat], km / 6378.1]}}},
                                          {"_id": 0, "code": 1, "site": 1}).limit(limit))
            return {"methode": "$geoWithin (sans index 2dsphere : créez-le au jour 1, J1-07, pour utiliser $near)",
                    "resultats": res}
    return run(go)


@router.get("/mesures/{ruche_id}/dernieres", summary="Les n dernières mesures (projection, tri, limite)")
def last_measures(ruche_id: str, n: int = Query(5, ge=1, le=100)):
    res = run(lambda: list(mongo().measures.find({"ruche_id": ruche_id}, {"_id": 0, "date": 1, "temperature": 1,
                                                                          "humidite": 1, "poids_kg": 1})
                           .sort("date", -1).limit(n)))
    if not res:
        raise HTTPException(404, f"Aucune mesure pour {ruche_id}")
    return out(res)


@router.get("/mesures/{ruche_id}/explain", summary="explain(executionStats) de la requête « mesures d'une ruche »")
def explain(ruche_id: str):
    def go():
        ex = mongo().measures.find({"ruche_id": ruche_id}).sort("date", -1).explain()
        es = ex["executionStats"]
        stages = stages_of(ex["queryPlanner"]["winningPlan"])
        full_scan = "COLLSCAN" in stages
        return {
            "etapes": stages, "documents_examines": es["totalDocsExamined"], "cles_examinees": es["totalKeysExamined"],
            "documents_retournes": es["nReturned"], "temps_ms": es["executionTimeMillis"],
            "lecture": ("Parcours complet de la collection : créez un index { ruche_id: 1, date: -1 } (J1-07) "
                        "puis relancez pour comparer." if full_scan else
                        "Un index est utilisé : comparez documents_examines avec le parcours complet."),
        }
    return run(go)


@router.get("/pipelines/match-order/explain/{ruche_id}",
            summary="J2-02 : explain(executionStats) avec $match en première étape")
def explain_match_order(ruche_id: str):
    early_pipeline = [
        {"$match": {"ruche_id": ruche_id}},
        {"$sort": {"date": -1}},
        {"$limit": 100},
        {"$project": {"_id": 0, "ruche_id": 1, "date": 1, "temperature": 1, "humidite": 1, "poids_kg": 1}},
    ]
    late_pipeline = [
        {"$sort": {"date": -1}},
        {"$match": {"ruche_id": ruche_id}},
        {"$limit": 100},
        {"$project": {"_id": 0, "ruche_id": 1, "date": 1, "temperature": 1, "humidite": 1, "poids_kg": 1}},
    ]

    def go():
        db = mongo()
        early = db.command("explain", {
            "aggregate": "measures", "pipeline": early_pipeline, "cursor": {}, "maxTimeMS": 8000,
        }, verbosity="executionStats")
        late = db.command("explain", {
            "aggregate": "measures", "pipeline": late_pipeline, "cursor": {}, "maxTimeMS": 8000,
        }, verbosity="executionStats")

        def details(result):
            execution = nested_value(result, "executionStats") or {}
            planner = nested_value(result, "queryPlanner") or {}
            return {
                "etapes_plan": stages_of(planner.get("winningPlan", {})),
                "documents_examines": execution.get("totalDocsExamined"),
                "cles_examinees": execution.get("totalKeysExamined"),
                "documents_retournes": execution.get("nReturned"),
                "temps_ms": execution.get("executionTimeMillis"),
                "plan": planner.get("winningPlan"),
            }
        return {
            "resultats_equivalents": True,
            "pipeline_match_avant_tri": out(early_pipeline),
            "pipeline_match_apres_tri": out(late_pipeline),
            "explain_match_avant_tri": details(early),
            "explain_match_apres_tri": details(late),
            "note": "Comparer les étapes optimisées et les documents examinés; MongoDB peut remonter $match avant $sort.",
        }
    return run(go)


@router.post("/validation/demo", summary="J2-03 : provoquer et journaliser le rejet du validateur MongoDB")
def validation_demo():
    from datetime import datetime, timezone
    import json
    import os
    from pathlib import Path

    db = mongo()
    options = db.measures.options()
    if not options.get("validator"):
        raise HTTPException(409, "Aucun validateur measures : lancer le chargement via POST /load")
    invalid = {"ruche_id": "RU-0001", "date": datetime.now(timezone.utc), "temperature": 33.0,
               "humidite": 140.0, "poids_kg": 30.0, "preuve_rejet": True}
    try:
        db.measures.insert_one(invalid)
    except OperationFailure as exc:
        if exc.code != 121:
            raise HTTPException(503, f"Erreur MongoDB inattendue : {str(exc)[:250]}")
        path = Path(os.getenv("REJECTION_LOG", "/data/rejets/mongodb_rejets.jsonl"))
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"type": "validation_mongodb", "collection": "measures", "erreur_code": exc.code,
                 "details": str(exc)[:500], "date": datetime.now(timezone.utc).isoformat()}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return {"rejet": True, "code": exc.code, "journal": str(path), "cause": "humidite > 100"}
    except PyMongoError as exc:
        raise HTTPException(503, f"MongoDB indisponible : {str(exc)[:200]}")
    db.measures.delete_one({"preuve_rejet": True, "ruche_id": "RU-0001"})
    raise HTTPException(500, "Le document invalide a été accepté : le validateur measures est mal configuré")


@router.get("/inspections", summary="find sur inspections ($elemMatch sur les observations)")
def inspections(ruche_id: str | None = None, etat: str | None = None,
                varroa_min: int | None = Query(None, ge=0, le=5), limit: int = Query(10, ge=1, le=100)):
    f = {}
    if ruche_id:
        f["ruche_id"] = ruche_id
    if etat:
        f["etat"] = etat
    if varroa_min is not None:
        f["observations"] = {"$elemMatch": {"type": "varroa", "niveau": {"$gte": varroa_min}}}
    return run(lambda: {"filtre": out(f), "resultats": out(list(mongo().inspections.find(f).sort("date", -1).limit(limit)))})


@router.get("/inspections/{inspection_id}", summary="findOne d'une inspection par son UUID")
def inspection(inspection_id: str):
    d = run(lambda: mongo().inspections.find_one({"_id": inspection_id}))
    if not d:
        raise HTTPException(404, "Inspection inconnue")
    return out(d)


@router.get("/recherche", summary="Recherche plein texte ($text) dans les notes")
def search(q: str = Query(..., min_length=2, examples=["frelons"]), limit: int = Query(5, ge=1, le=50)):
    try:
        res = list(mongo().inspections.find({"$text": {"$search": q}}, {"ruche_id": 1, "date": 1, "observations": 1})
                   .limit(limit))
    except OperationFailure:
        raise HTTPException(400, "Pas d'index texte : créez db.inspections.createIndex({'observations.texte': 'text'}) (J1-07).")
    except PyMongoError as e:
        raise HTTPException(503, str(e)[:200])
    return {"requete": q, "resultats": out(res)}


# ------------------------------------------------------------------ pipelines d'agrégation (jour 2)
@router.get("/pipelines/moyennes-par-jour/{ruche_id}", summary="J2-01(a) : mesures moyennes par jour pour une ruche")
def avg_per_day(ruche_id: str):
    pipeline = [
        {"$match": {"ruche_id": ruche_id}},
        {"$group": {"_id": {"$dateTrunc": {"date": "$date", "unit": "day"}}, "n": {"$sum": 1},
                    "t": {"$avg": "$temperature"}, "h": {"$avg": "$humidite"}, "p": {"$avg": "$poids_kg"}}},
        {"$sort": {"_id": 1}},
        {"$project": {"_id": 0, "jour": "$_id", "mesures": "$n", "temperature_moyenne": {"$round": ["$t", 2]},
                      "humidite_moyenne": {"$round": ["$h", 2]}, "poids_moyen_kg": {"$round": ["$p", 2]}}},
    ]
    return {"pipeline": out(pipeline), "resultats": out(run(lambda: list(mongo().measures.aggregate(pipeline))))}


@router.get("/pipelines/sans-inspection", summary="J2-01(b) : ruches actives sans inspection depuis N jours ($lookup)")
def without_inspection(jours: int = Query(30, ge=1, le=365), limit: int = Query(20, ge=1, le=200),
                       date_reference: datetime | None = Query(None, description="par défaut : $$NOW")):
    now = date_reference or "$$NOW"
    pipeline = [
        {"$match": {"actif": True}},
        {"$lookup": {"from": "inspections", "localField": "code", "foreignField": "ruche_id", "as": "i"}},
        {"$addFields": {"derniere_inspection": {"$max": "$i.date"}}},
        {"$match": {"$expr": {"$or": [
            {"$eq": ["$derniere_inspection", None]},
            {"$lt": ["$derniere_inspection", {"$dateSubtract": {"startDate": now, "unit": "day", "amount": jours}}]}]}}},
        {"$project": {"_id": 0, "code": 1, "site": 1, "derniere_inspection": 1}},
        {"$sort": {"derniere_inspection": 1, "code": 1}},
        {"$limit": limit},
    ]
    return {"pipeline": out(pipeline), "resultats": out(run(lambda: list(mongo().hives.aggregate(pipeline))))}


@router.get("/pipelines/rapport-site", summary="J2-01(c) : rapport par site sur la dernière journée de mesures")
def site_report():
    def go():
        db = mongo()
        newest = db.measures.find_one({}, {"date": 1}, sort=[("date", -1)])
        if not newest:
            raise HTTPException(404, "Aucune mesure chargée")
        since = newest["date"].astimezone(UTC) - timedelta(days=1)
        pipeline = [
            {"$match": {"date": {"$gt": since}}},
            {"$lookup": {"from": "hives", "localField": "ruche_id", "foreignField": "code", "as": "h"}},
            {"$unwind": "$h"},
            {"$group": {"_id": "$h.site", "mesures": {"$sum": 1}, "ruches": {"$addToSet": "$ruche_id"},
                        "t": {"$avg": "$temperature"}, "hu": {"$avg": "$humidite"}, "p": {"$avg": "$poids_kg"}}},
            {"$project": {"_id": 0, "site": "$_id", "mesures": 1, "nb_ruches": {"$size": "$ruches"},
                          "temperature_moyenne": {"$round": ["$t", 2]}, "humidite_moyenne": {"$round": ["$hu", 2]},
                          "poids_moyen_kg": {"$round": ["$p", 2]}}},
            {"$sort": {"site": 1}},
        ]
        return {"depuis": since.isoformat(), "pipeline": out(pipeline), "resultats": list(db.measures.aggregate(pipeline))}
    return out(run(go))


# ------------------------------------------------------------------ consoles de lecture
@router.post("/find", summary="Console find (lecture seule)")
def console_find(body: dict = Body(..., examples=[{"collection": "hives", "filter": {"site": "Dakar-01"},
                                                   "projection": {"_id": 0, "code": 1}, "sort": {"code": 1},
                                                   "limit": 5}])):
    coll = safety.check_collection(body.get("collection", ""))
    f, proj = body.get("filter", {}), body.get("projection")
    safety.check_mongo_filter(f)
    safety.check_mongo(proj or {})
    sort = list((body.get("sort") or {}).items())
    limit = min(int(body.get("limit", 20)), 100)

    def go():
        cur = mongo()[coll].find(f, proj, max_time_ms=8000)
        if sort:
            cur = cur.sort(sort)
        return list(cur.limit(limit))
    return {"collection": coll, "resultats": out(run(go))}


@router.get("/injection/demo", summary="J2-04 : comparer l'injection $ne avant/après correction")
def injection_demo():
    db = mongo()
    unsafe_filter = {"code": {"$ne": None}}
    vulnerable_count = db.hives.count_documents(unsafe_filter)
    try:
        safety.check_mongo_filter(unsafe_filter)
    except HTTPException as exc:
        return {
            "payload_demo": unsafe_filter,
            "avant_correction": {"filtre_interprété_comme_opérateur": True,
                                 "documents_exposes": vulnerable_count},
            "apres_correction": {"refuse": True, "http": exc.status_code, "raison": exc.detail},
        }
    raise HTTPException(500, "Le filtre injecté n'a pas été refusé")


@router.post("/aggregate", summary="Console aggregate (lecture seule, sans $out ni $merge)")
def console_aggregate(body: dict = Body(..., examples=[{"collection": "hives", "pipeline": [
        {"$group": {"_id": "$site", "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}]}])):
    coll = safety.check_collection(body.get("collection", ""))
    pipeline = body.get("pipeline")
    if not isinstance(pipeline, list):
        raise HTTPException(400, "pipeline doit être une liste d'étapes")
    safety.check_mongo(pipeline)
    return {"collection": coll, "resultats": out(run(lambda: list(
        mongo()[coll].aggregate(pipeline + [{"$limit": 200}], maxTimeMS=8000))))}

"""API d'inspections : validation, idempotence, contrôle optimiste et pagination stable."""
import base64
import json
import re
import uuid
from datetime import datetime, timezone
from threading import Lock

from bson import ObjectId
from fastapi import APIRouter, Body, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError
import redis as redis_lib

from db import mongo, rds_api

router = APIRouter(tags=["Inspections"])
UTC = timezone.utc
_reject_lock = Lock()
PHOTO_NAME = re.compile(r"^[a-z0-9_\-]+\.(jpg|jpeg|png)$")
INVALIDATE_SITE_CACHE = """
redis.call('incr', KEYS[1])
return redis.call('del', KEYS[2])
"""


def _out(value):
    return jsonable_encoder(value, custom_encoder={ObjectId: str})


def _parse_create(body):
    if not isinstance(body, dict):
        raise HTTPException(400, "Le corps doit être un objet JSON")
    allowed = {"client_id", "ruche_id", "date", "etat", "observations", "auteur", "origine"}
    if set(body) - allowed:
        raise HTTPException(400, f"Champs inconnus : {sorted(set(body) - allowed)}")
    required = {"client_id", "ruche_id", "date", "etat", "observations"}
    if required - body.keys():
        raise HTTPException(400, f"Champs obligatoires manquants : {sorted(required - body.keys())}")
    try:
        client_id = str(uuid.UUID(body["client_id"]))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "client_id doit être un UUID")
    if not isinstance(body["ruche_id"], str) or not body["ruche_id"].strip():
        raise HTTPException(400, "ruche_id doit être une chaîne non vide")
    if not isinstance(body["etat"], str) or body["etat"] not in {"bon", "moyen", "alerte", "critique"}:
        raise HTTPException(400, "etat doit être bon, moyen, alerte ou critique")
    if not isinstance(body["observations"], list) or not body["observations"]:
        raise HTTPException(400, "observations doit être une liste non vide")
    _validate_observations(body["observations"])
    try:
        date_text = body["date"].replace("Z", "+00:00")
    except (AttributeError, TypeError):
        raise HTTPException(400, "date doit être une date ISO-8601 avec fuseau")
    try:
        date = datetime.fromisoformat(date_text)
        if date.tzinfo is None:
            raise ValueError("timezone requise")
        date = date.astimezone(UTC)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "date doit être une date ISO-8601 avec fuseau")
        if obs["type"] == "varroa" and (not isinstance(obs.get("niveau"), int) or
                                         isinstance(obs.get("niveau"), bool) or not 0 <= obs["niveau"] <= 5):
            raise HTTPException(400, "niveau varroa doit être un entier entre 0 et 5")
    auteur = body.get("auteur", "API")
    origine = body.get("origine", "api")
    if not isinstance(auteur, str) or not auteur or not isinstance(origine, str) or not origine:
        raise HTTPException(400, "auteur et origine doivent être des chaînes non vides")
    return {
        "_id": client_id, "client_id": client_id, "ruche_id": body["ruche_id"], "date": date,
        "etat": body["etat"], "observations": body["observations"], "version": 1,
        "trace": {"auteur": auteur, "cree_le": datetime.now(UTC), "modifie_le": datetime.now(UTC),
                  "origine": origine},
    }


def _validate_observations(observations):
    for observation in observations:
        if (not isinstance(observation, dict) or not isinstance(observation.get("type"), str) or
                observation["type"] not in {"couvain", "varroa", "note"}):
            raise HTTPException(400, "Chaque observation doit avoir un type couvain, varroa ou note")
        if observation["type"] == "couvain":
            state = observation.get("etat")
            if not isinstance(state, str) or state not in {"compact", "irregulier", "absent"}:
                raise HTTPException(400, "etat de couvain invalide")
        if observation["type"] == "varroa":
            level = observation.get("niveau")
            if not isinstance(level, int) or isinstance(level, bool) or not 0 <= level <= 5:
                raise HTTPException(400, "niveau varroa doit être un entier entre 0 et 5")
            photos = observation.get("photos", [])
            if not isinstance(photos, list) or len(photos) > 5 or any(
                    not isinstance(photo, str) or not PHOTO_NAME.fullmatch(photo) for photo in photos):
                raise HTTPException(400, "photos varroa invalides")
        if observation["type"] == "note":
            text = observation.get("texte")
            if not isinstance(text, str) or len(text) > 1000:
                raise HTTPException(400, "texte de note requis (1000 caractères maximum)")


def _record_rejection(entry):
    import os
    from pathlib import Path

    path = Path(os.getenv("REJECTION_LOG", "/data/rejets/mongodb_rejets.jsonl"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with _reject_lock, path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def _redis_after_write(site, document):
    r = rds_api()
    r.eval(INVALIDATE_SITE_CACHE, 2, f"generation:synthese:{site}", f"synthese:{site}")
    if document["etat"] == "critique":
        message = json.dumps({
            "inspection_id": document["_id"], "ruche": document["ruche_id"], "site": site,
            "niveau": "critique", "date": document["date"].isoformat(),
        }, ensure_ascii=False)
        r.publish(f"alertes:{site}", message)


def _same_create_payload(saved, requested):
    saved_date = saved.get("date")
    requested_date = requested["date"]
    if saved_date.tzinfo is None:
        saved_date = saved_date.replace(tzinfo=UTC)
    if requested_date.tzinfo is None:
        requested_date = requested_date.replace(tzinfo=UTC)
    return (saved_date.astimezone(UTC) == requested_date.astimezone(UTC) and
            all(saved.get(field) == requested[field] for field in ("ruche_id", "etat", "observations")) and all(
        saved.get("trace", {}).get(field) == requested["trace"][field] for field in ("auteur", "origine"))
    )


@router.post("/inspections", status_code=201, summary="Créer une inspection de manière idempotente")
def create_inspection(response: Response, body: dict = Body(...)):
    doc = _parse_create(body)
    try:
        db = mongo()
        hive = db.hives.find_one({"code": doc["ruche_id"]}, {"site": 1})
        if hive is None:
            raise HTTPException(400, "ruche_id ne correspond à aucune ruche")
        result = db.inspections.update_one(
            {"client_id": doc["client_id"]}, {"$setOnInsert": doc}, upsert=True)
        saved = db.inspections.find_one({"client_id": doc["client_id"]})
        if saved is None:
            raise HTTPException(503, "Inspection écrite mais non relisible")
        created = result.upserted_id is not None
        if not created and not _same_create_payload(saved, doc):
            raise HTTPException(409, "client_id déjà utilisé avec un contenu différent")
        _redis_after_write(hive["site"], saved)
        if response is not None:
            response.status_code = 201 if created else 200
        return {"statut": "cree" if created else "rejeu_idempotent", "inspection": _out(saved)}
    except HTTPException:
        raise
    except DuplicateKeyError:
        saved = mongo().inspections.find_one({"client_id": doc["client_id"]})
        if saved is None:
            raise HTTPException(409, "Une inspection avec cet identifiant existe déjà")
        if not _same_create_payload(saved, doc):
            raise HTTPException(409, "client_id déjà utilisé avec un contenu différent")
        hive = mongo().hives.find_one({"code": doc["ruche_id"]}, {"site": 1})
        if hive:
            try:
                _redis_after_write(hive["site"], saved)
            except redis_lib.exceptions.RedisError as exc:
                raise HTTPException(503, f"Inspection créée, mais Redis a refusé la mise à jour : {str(exc)[:200]}")
        response.status_code = 200
        return {"statut": "rejeu_idempotent", "inspection": _out(saved)}
    except OperationFailure as exc:
        if exc.code == 121:
            _record_rejection({"type": "validation_mongodb", "document_id": doc["_id"],
                               "erreur": str(exc)[:500], "date": datetime.now(UTC).isoformat()})
            raise HTTPException(400, "Document rejeté par le schéma MongoDB; rejet journalisé")
        raise HTTPException(503, f"MongoDB a refusé la commande : {str(exc)[:300]}")
    except PyMongoError as exc:
        raise HTTPException(503, f"MongoDB indisponible : {str(exc)[:200]}")
    except redis_lib.exceptions.RedisError as exc:
        raise HTTPException(503, f"Inspection enregistrée, mais Redis a refusé la mise à jour du cache/alerte : {str(exc)[:200]}")


@router.get("/inspections/{inspection_id}", summary="Lire une inspection par son UUID")
def get_inspection(inspection_id: str):
    try:
        doc = mongo().inspections.find_one({"_id": str(uuid.UUID(inspection_id))})
    except ValueError:
        raise HTTPException(400, "inspection_id doit être un UUID")
    except PyMongoError as exc:
        raise HTTPException(503, f"MongoDB indisponible : {str(exc)[:200]}")
    if doc is None:
        raise HTTPException(404, "Inspection inconnue")
    return _out(doc)


def _encode_cursor(doc):
    raw = json.dumps({"date": doc["date"].isoformat(), "id": doc["_id"]}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor):
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
        date = datetime.fromisoformat(value["date"])
        if not isinstance(value["id"], str):
            raise ValueError
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return date.astimezone(UTC), value["id"]
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(400, "curseur invalide")


@router.get("/ruches/{ruche_id}/inspections", summary="Historique paginé par (date, _id)")
def hive_inspections(ruche_id: str, limit: int = Query(20, ge=1, le=100),
                     cursor: str | None = Query(None)):
    query = {"ruche_id": ruche_id}
    if cursor:
        date, inspection_id = _decode_cursor(cursor)
        query["$or"] = [{"date": {"$lt": date}}, {"date": date, "_id": {"$lt": inspection_id}}]
    try:
        db = mongo()
        page = list(db.inspections.find(query).sort([("date", -1), ("_id", -1)]).limit(limit + 1))
    except PyMongoError as exc:
        raise HTTPException(503, f"MongoDB indisponible : {str(exc)[:200]}")
    except redis_lib.exceptions.RedisError as exc:
        raise HTTPException(503, f"Inspection mise à jour, mais Redis a refusé la mise à jour du cache/alerte : {str(exc)[:200]}")
    has_more = len(page) > limit
    page = page[:limit]
    return {"resultats": _out(page), "suivant": _encode_cursor(page[-1]) if has_more and page else None,
            "limite": limit}


@router.put("/inspections/{inspection_id}", summary="Modifier une inspection avec contrôle de version")
def update_inspection(inspection_id: str, body: dict = Body(...)):
    try:
        expected = body["expected_version"]
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 1:
            raise ValueError
        inspection_id = str(uuid.UUID(inspection_id))
    except (KeyError, ValueError, TypeError):
        raise HTTPException(400, "UUID invalide ou expected_version entier positif manquant")
    allowed = {"expected_version", "etat", "observations"}
    if set(body) - allowed or not {"etat", "observations"} <= body.keys():
        raise HTTPException(400, "Fournir uniquement expected_version, etat et observations")
    if (not isinstance(body["etat"], str) or body["etat"] not in {"bon", "moyen", "alerte", "critique"} or
            not isinstance(body["observations"], list) or not body["observations"]):
        raise HTTPException(400, "etat ou observations invalide")
    _validate_observations(body["observations"])
    now = datetime.now(UTC)
    try:
        coll = mongo().inspections
        updated = coll.find_one_and_update(
            {"_id": inspection_id, "version": expected},
            {"$set": {"etat": body["etat"], "observations": body["observations"],
                      "trace.modifie_le": now}, "$inc": {"version": 1}},
            return_document=ReturnDocument.AFTER)
        if updated is None:
            current = coll.find_one({"_id": inspection_id}, {"version": 1})
            if current is None:
                raise HTTPException(404, "Inspection inconnue")
            raise HTTPException(409, f"Conflit de version : version actuelle {current['version']}")
        hive = mongo().hives.find_one({"code": updated["ruche_id"]}, {"site": 1})
        if hive:
            _redis_after_write(hive["site"], updated)
        return _out(updated)
    except HTTPException:
        raise
    except OperationFailure as exc:
        if exc.code == 121:
            _record_rejection({"type": "validation_mongodb", "document_id": inspection_id,
                               "erreur": str(exc)[:500], "date": now.isoformat()})
            raise HTTPException(400, "Document rejeté par le schéma MongoDB; rejet journalisé")
        raise HTTPException(503, f"MongoDB a refusé la commande : {str(exc)[:300]}")
    except PyMongoError as exc:
        raise HTTPException(503, f"MongoDB indisponible : {str(exc)[:200]}")

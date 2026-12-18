"""Commandes d'affichage PostgreSQL. Le compte lecture seule ne voit pas les colonnes personnelles."""
import psycopg
from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.encoders import jsonable_encoder

import safety
from db import pg

router = APIRouter(prefix="/postgres", tags=["PostgreSQL"])
USER_COLUMNS = "code, role, cooperative_id, site_code, pays, actif, consentement_donnees, consentement_le, cree_le"


def query(sql: str, params=(), limit: int | None = None):
    try:
        with pg() as conn:
            cur = conn.execute(sql, params)
            rows = cur.fetchmany(limit) if limit else cur.fetchall()
            return jsonable_encoder(rows)
    except psycopg.errors.InsufficientPrivilege as e:
        raise HTTPException(403, f"Droit insuffisant pour le compte lecture seule : {str(e).splitlines()[0]}")
    except psycopg.errors.QueryCanceled:
        raise HTTPException(408, "Requête interrompue : délai de 5 s dépassé")
    except psycopg.Error as e:
        raise HTTPException(400, f"PostgreSQL : {str(e).splitlines()[0][:300]}")


@router.get("/tables", summary="\\dt : tables, colonnes visibles et nombre de lignes")
def tables():
    cols = query("SELECT table_name, column_name, data_type FROM information_schema.columns "
                 "WHERE table_schema = 'public' ORDER BY table_name, ordinal_position")
    out = {}
    for c in cols:
        out.setdefault(c["table_name"], {"colonnes": []})["colonnes"].append(f"{c['column_name']} ({c['data_type']})")
    for name in out:
        out[name]["lignes"] = query(f'SELECT count(*) AS n FROM "{name}"')[0]["n"]  # noms issus du catalogue
    return out


@router.get("/sites", summary="SELECT sur sites, avec le pays")
def sites():
    return query("SELECT s.code, s.nom, p.nom AS pays, s.latitude, s.longitude, "
                 "(SELECT count(*) FROM ruches r WHERE r.site_code = s.code) AS nb_ruches "
                 "FROM sites s JOIN pays p ON p.code = s.pays ORDER BY s.code")


@router.get("/utilisateurs", summary="Utilisateurs (sans nom, e-mail ni téléphone : minimisation des données)")
def users(role: str | None = None, pays: str | None = None, limit: int = Query(20, ge=1, le=200)):
    where, params = [], []
    for col, val in (("role", role), ("pays", pays)):
        if val:
            where.append(f"{col} = %s")
            params.append(val)
    sql = f"SELECT {USER_COLUMNS} FROM utilisateurs" + (" WHERE " + " AND ".join(where) if where else "") + \
          " ORDER BY code LIMIT %s"
    return {"par_role": query("SELECT role, count(*) AS n FROM utilisateurs GROUP BY role ORDER BY role"),
            "resultats": query(sql, (*params, limit))}


@router.get("/ruches", summary="Référentiel des ruches")
def hives(site: str | None = None, limit: int = Query(20, ge=1, le=200)):
    sql = "SELECT code, site_code, cooperative_id, espece, type_ruche, actif, latitude, longitude FROM ruches"
    if site:
        return query(sql + " WHERE site_code = %s ORDER BY code LIMIT %s", (site, limit))
    return query(sql + " ORDER BY code LIMIT %s", (limit,))


@router.get("/ruches-proches", summary="Ruches proches d'un point (PostGIS si disponible, sinon formule de haversine)")
def nearby(lon: float = -4.0083, lat: float = 5.36, km: float = Query(20, gt=0, le=500),
           limit: int = Query(10, ge=1, le=100)):
    has_postgis = bool(query("SELECT 1 FROM pg_extension WHERE extname = 'postgis'"))
    if has_postgis:
        rows = query("SELECT code, site_code, round((ST_Distance(position, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography) / 1000)::numeric, 2) AS km "
                     "FROM ruches WHERE ST_DWithin(position, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s) "
                     "ORDER BY km LIMIT %s", (lon, lat, lon, lat, km * 1000, limit))
        return {"methode": "PostGIS ST_DWithin / ST_Distance", "resultats": rows}
    hav = ("6371.0088 * 2 * asin(sqrt(power(sin(radians(latitude - %s) / 2), 2) + cos(radians(%s)) * "
           "cos(radians(latitude)) * power(sin(radians(longitude - %s) / 2), 2)))")
    rows = query(f"SELECT code, site_code, round(({hav})::numeric, 2) AS km FROM ruches "
                 f"WHERE {hav} <= %s ORDER BY km LIMIT %s", (lat, lat, lon, lat, lat, lon, km, limit))
    return {"methode": "haversine en SQL (PostGIS absent)", "resultats": rows}


@router.get("/recoltes/stats", summary="Agrégation : récoltes par pays et type de miel")
def harvest_stats():
    return query("SELECT p.nom AS pays, r.type_miel, r.devise, count(*) AS recoltes, "
                 "round(sum(r.quantite_kg), 1) AS total_kg, round(avg(r.prix_fcfa_kg)) AS prix_moyen_fcfa_kg "
                 "FROM recoltes r JOIN ruches h ON h.code = r.ruche_code JOIN sites s ON s.code = h.site_code "
                 "JOIN pays p ON p.code = s.pays GROUP BY p.nom, r.type_miel, r.devise ORDER BY p.nom, r.type_miel")


@router.post("/requete", summary="Console SQL (SELECT uniquement, transaction en lecture seule)")
def console(body: dict = Body(..., examples=[{"sql": "SELECT site_code, count(*) FROM ruches GROUP BY site_code"}])):
    q = safety.check_sql(body.get("sql", ""))
    rows = query(q, limit=200)
    return {"requete": q, "lignes": len(rows), "resultats": rows}

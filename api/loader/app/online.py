"""Vérifications en ligne (facultatives) des références, pour ne pas se fier qu'au fichier local.

 - Open-Meteo Geocoding : chaque site existe-t-il bien dans le bon pays, à moins de 40 km des
   coordonnées du référentiel ?
 - REST Countries : indicatif téléphonique et devise de chaque pays.

Mode « auto » : si le réseau est indisponible, on le signale et on continue (jamais bloquant).
"""
import httpx

from validators import haversine_km

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
COUNTRIES_URL = "https://restcountries.com/v3.1/alpha/{code}"
TOLERANCE_KM = 40


def run_online_checks(ref: dict, mode: str, client: httpx.Client | None = None, timeout: float = 4.0) -> dict:
    if mode == "false":
        return {"statut": "desactive", "verifications": []}
    own = client is None
    client = client or httpx.Client(timeout=timeout, headers={"User-Agent": "queenbee-tp/1.0"})
    checks = []
    try:
        for s in ref["sites"]:
            r = client.get(GEOCODING_URL, params={"name": s["geocode_nom"], "count": 10, "language": "fr", "format": "json"})
            r.raise_for_status()
            cands = [x for x in r.json().get("results", []) if x.get("country_code") == s["pays"]]
            if not cands:
                checks.append({"type": "site", "code": s["code"], "ok": False, "detail": "ville introuvable dans ce pays"})
                continue
            best = min(cands, key=lambda x: haversine_km(s["lat"], s["lon"], x["latitude"], x["longitude"]))
            km = haversine_km(s["lat"], s["lon"], best["latitude"], best["longitude"])
            checks.append({"type": "site", "code": s["code"], "ok": km <= TOLERANCE_KM,
                           "ecart_km": round(km, 1), "source": "open-meteo geocoding"})
        for code, p in ref["pays"].items():
            r = client.get(COUNTRIES_URL.format(code=code), params={"fields": "idd,currencies"})
            r.raise_for_status()
            data = r.json()
            data = data[0] if isinstance(data, list) else data
            idd = data.get("idd", {})
            prefixes = [idd.get("root", "") + sfx for sfx in idd.get("suffixes", [])]
            currencies = list(data.get("currencies", {}))
            checks.append({"type": "pays", "code": code, "source": "restcountries",
                           "ok": p["indicatif"] in prefixes and p["devise"] in currencies,
                           "indicatif_en_ligne": prefixes[:3], "devises_en_ligne": currencies})
    except (httpx.HTTPError, OSError, ValueError, KeyError) as e:
        return {"statut": "indisponible", "detail": f"{type(e).__name__}: {str(e)[:150]}", "verifications": checks}
    finally:
        if own:
            client.close()
    ko = [c for c in checks if not c["ok"]]
    return {"statut": "ok" if not ko else "ecarts", "verifications": checks, "ecarts": len(ko)}

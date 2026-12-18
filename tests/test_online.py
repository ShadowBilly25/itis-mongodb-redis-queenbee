"""Vérifications en ligne testées avec un faux serveur HTTP (httpx.MockTransport).

Ce test valide la logique (comparaison, tolérance, dégradation sans réseau), pas les vrais services
Open-Meteo et REST Countries, qui n'étaient pas joignables au moment de l'écriture.
"""
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api" / "loader" / "app"))
import online  # noqa: E402

REF = json.loads((ROOT / "reference" / "reference.json").read_text(encoding="utf-8"))
IDD = {"SN": ("+2", ["21"], "XOF"), "CI": ("+2", ["25"], "XOF"), "CM": ("+2", ["37"], "XAF")}


def handler(request: httpx.Request) -> httpx.Response:
    if "geocoding" in request.url.host:
        name = request.url.params["name"]
        site = next(s for s in REF["sites"] if s["geocode_nom"] == name)
        return httpx.Response(200, json={"results": [
            {"country_code": site["pays"], "latitude": site["lat"] + 0.02, "longitude": site["lon"]},
            {"country_code": "FR", "latitude": 48.0, "longitude": 2.0}]})
    code = request.url.path.rsplit("/", 1)[1]
    root, suffixes, cur = IDD[code]
    return httpx.Response(200, json=[{"idd": {"root": root, "suffixes": suffixes}, "currencies": {cur: {}}}])


def test_all_references_confirmed():
    out = online.run_online_checks(REF, "auto", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert out["statut"] == "ok"
    assert len(out["verifications"]) == len(REF["sites"]) + len(REF["pays"])


def test_wrong_country_is_flagged():
    def bad(request):
        if "geocoding" in request.url.host:
            return httpx.Response(200, json={"results": [{"country_code": "FR", "latitude": 1, "longitude": 1}]})
        return handler(request)
    out = online.run_online_checks(REF, "auto", client=httpx.Client(transport=httpx.MockTransport(bad)))
    assert out["statut"] == "ecarts" and out["ecarts"] == len(REF["sites"])


def test_wrong_calling_code_is_flagged():
    def bad(request):
        if "restcountries" in request.url.host and request.url.path.endswith("/SN"):
            return httpx.Response(200, json=[{"idd": {"root": "+2", "suffixes": ["99"]}, "currencies": {"XOF": {}}}])
        return handler(request)
    out = online.run_online_checks(REF, "auto", client=httpx.Client(transport=httpx.MockTransport(bad)))
    assert [c["code"] for c in out["verifications"] if not c["ok"]] == ["SN"]


def test_network_failure_degrades_without_raising():
    def down(request):
        raise httpx.ConnectError("réseau indisponible")
    out = online.run_online_checks(REF, "auto", client=httpx.Client(transport=httpx.MockTransport(down)))
    assert out["statut"] == "indisponible"


def test_disabled():
    assert online.run_online_checks(REF, "false")["statut"] == "desactive"

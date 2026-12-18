import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import mongomock
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api" / "app"))

import inspection_routes  # noqa: E402
import main  # noqa: E402


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expiries = {}
        self.published = []

    def eval(self, script, number_of_keys, *args):
        if "local n = redis.call('incr'" in script:
            key, ttl = args
            count = int(self.values.get(key, 0)) + 1
            self.values[key] = count
            if count == 1:
                self.expiries[key] = int(ttl)
            return count
        if "zremrangebyscore" in script:
            return [1, 1]
        if "if generation ~= ARGV[1]" in script:
            generation_key, cache_key, expected, value, ttl = args
            if str(self.values.get(generation_key, "0")) != str(expected):
                return 0
            self.values[cache_key] = value
            self.expiries[cache_key] = int(ttl)
            return 1
        if "redis.call('incr', KEYS[1])" in script:
            generation_key, cache_key = args
            self.values[generation_key] = int(self.values.get(generation_key, 0)) + 1
            return self.delete(cache_key)
        if "redis.call('get', KEYS[1])" in script:
            key, owner = args
            if self.values.get(key) == owner:
                return self.delete(key)
            return 0
        return 1

    def delete(self, *keys):
        removed = 0
        for key in keys:
            removed += key in self.values
            self.values.pop(key, None)
            self.expiries.pop(key, None)
        return removed

    def publish(self, channel, message):
        self.published.append((channel, message))
        return 1

    def ttl(self, key):
        return self.expiries.get(key, -2)

    def get(self, key):
        value = self.values.get(key)
        return str(value) if value is not None else None

    def hset(self, key, mapping):
        self.values[key] = mapping

    def expire(self, key, ttl):
        self.expiries[key] = ttl

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.values:
            return None
        self.values[key] = value
        if ex:
            self.expiries[key] = ex
        return True


@pytest.fixture
def api(monkeypatch):
    database = mongomock.MongoClient()["queenbee"]
    database.hives.insert_one({"code": "RU-0001", "site": "Dakar-01", "actif": True})
    fake_redis = FakeRedis()
    monkeypatch.setattr(inspection_routes, "mongo", lambda: database)
    monkeypatch.setattr(main.mongo_routes, "mongo", lambda: database)
    monkeypatch.setattr(inspection_routes, "rds_api", lambda: fake_redis)
    monkeypatch.setattr(main.redis_routes, "mongo", lambda: database)
    monkeypatch.setattr(main.redis_routes, "rds_api", lambda: fake_redis)
    main.redis_routes.CACHE_MONGO_QUERIES = 0
    monkeypatch.setattr(main, "rds_api", lambda: fake_redis)
    with TestClient(main.app) as client:
        yield client, database


def valid_body(client_id=None):
    return {
        "client_id": client_id or str(uuid.uuid4()),
        "ruche_id": "RU-0001",
        "date": "2026-12-17T09:00:00Z",
        "etat": "bon",
        "observations": [{"type": "varroa", "niveau": 1}],
    }


def test_create_is_idempotent_and_conflicting_replay_is_409(api):
    client, database = api
    body = valid_body()
    first = client.post("/inspections", json=body)
    replay = client.post("/inspections", json=body)
    conflict = client.post("/inspections", json={**body, "etat": "critique"})

    assert first.status_code == 201
    assert replay.status_code == 200, replay.text
    assert replay.json()["statut"] == "rejeu_idempotent"
    assert conflict.status_code == 409
    assert database.inspections.count_documents({}) == 1


def test_input_validation_and_version_conflict(api):
    client, database = api
    assert client.post("/inspections", json={**valid_body(), "etat": {"$ne": None}}).status_code == 400
    body = valid_body()
    created = client.post("/inspections", json=body)
    inspection_id = created.json()["inspection"]["_id"]

    updated = client.put(f"/inspections/{inspection_id}", json={
        "expected_version": 1, "etat": "alerte", "observations": body["observations"],
    })
    stale = client.put(f"/inspections/{inspection_id}", json={
        "expected_version": 1, "etat": "bon", "observations": body["observations"],
    })
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert stale.status_code == 409
    assert database.inspections.find_one({"_id": inspection_id})["version"] == 2


def test_cursor_pagination_is_stable_for_equal_dates(api):
    client, database = api
    date = "2026-12-17T09:00:00Z"
    ids = sorted(str(uuid.uuid4()) for _ in range(5))
    for inspection_id in ids:
        database.inspections.insert_one({
            "_id": inspection_id, "client_id": inspection_id, "ruche_id": "RU-0001",
            "date": datetime.fromisoformat(date.replace("Z", "+00:00")),
            "etat": "bon", "observations": [{"type": "varroa", "niveau": 1}],
            "version": 1, "trace": {"auteur": "test", "cree_le": datetime.now(timezone.utc),
                                    "modifie_le": datetime.now(timezone.utc), "origine": "test"},
        })

    first = client.get("/ruches/RU-0001/inspections?limit=2").json()
    second = client.get("/ruches/RU-0001/inspections", params={"limit": 2, "cursor": first["suivant"]}).json()
    assert "suivant" in second, second
    third = client.get("/ruches/RU-0001/inspections", params={"limit": 2, "cursor": second["suivant"]}).json()
    returned = [row["_id"] for page in (first, second, third) for row in page["resultats"]]

    assert len(returned) == 5
    assert len(set(returned)) == 5
    assert first["suivant"] and second["suivant"] and third["suivant"] is None


def test_ne_operator_injection_is_demonstrated_and_rejected(api):
    client, _ = api
    unsafe_console = client.post("/mongo/find", json={
        "collection": "hives", "filter": {"code": {"$ne": None}},
    })
    demo = client.get("/mongo/injection/demo")

    assert unsafe_console.status_code == 400
    assert demo.status_code == 200
    assert "avant_correction" in demo.json(), demo.text
    assert demo.json()["avant_correction"]["documents_exposes"] == 1
    assert demo.json()["apres_correction"]["http"] == 400


def test_login_is_blocked_after_five_failures(api, monkeypatch):
    client, _ = api
    monkeypatch.setenv("DEMO_LOGIN_USER", "demo")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "strong-demo-password")
    fake = FakeRedis()
    monkeypatch.setattr(main.redis_routes, "rds_api", lambda: fake)

    for attempt in range(4):
        response = client.post("/redis/auth/login", json={"user": "demo", "password": "wrong"})
        assert response.status_code == 401, attempt
    blocked = client.post("/redis/auth/login", json={"user": "demo", "password": "wrong"})
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "900"


def test_successful_login_resets_failure_counter(api, monkeypatch):
    client, _ = api
    monkeypatch.setenv("DEMO_LOGIN_USER", "demo")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "strong-demo-password")
    fake = FakeRedis()
    monkeypatch.setattr(main.redis_routes, "rds_api", lambda: fake)
    for _ in range(4):
        assert client.post("/redis/auth/login", json={"user": "demo", "password": "wrong"}).status_code == 401
    success = client.post("/redis/auth/login", json={"user": "demo", "password": "strong-demo-password"})
    assert success.status_code == 200
    assert not any(key.startswith("echecs:") for key in fake.values)


def test_cache_aside_hits_ttl_invalidation_and_critical_pubsub(api):
    client, database = api
    fake = main.redis_routes.rds_api()
    database.measures.insert_one({
        "ruche_id": "RU-0001", "date": datetime(2026, 12, 17, tzinfo=timezone.utc),
        "temperature": 34.0, "humidite": 55.0, "poids_kg": 30.0,
    })
    first = client.get("/redis/synthese/Dakar-01")
    second = client.get("/redis/synthese/Dakar-01")
    assert first.status_code == 200, first.text
    assert first.json()["cache"] == "ECHEC (miss)"
    assert second.status_code == 200 and second.json()["cache"] == "SUCCES (hit)"
    assert 300 <= first.json()["ttl_secondes"] <= 420
    assert main.redis_routes.CACHE_MONGO_QUERIES == 2

    body = valid_body()
    body["etat"] = "critique"
    saved = client.post("/inspections", json=body)
    refreshed = client.get("/redis/synthese/Dakar-01")
    assert saved.status_code == 201
    assert len(fake.published) == 1
    assert refreshed.json()["cache"] == "ECHEC (miss)"

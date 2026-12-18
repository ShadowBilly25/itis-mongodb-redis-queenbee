"""Send at least 100 identical API requests and report Redis INFO/Mongo counter deltas."""
import argparse
import json
import time
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path


def get_json(url):
    while True:
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            time.sleep(max(1, int(error.headers.get("Retry-After", "1"))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--site", default="Dakar-01")
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.count < 100:
        parser.error("--count must be at least 100")

    info_url = args.base_url.rstrip("/") + "/redis/info"
    cache_url = args.base_url.rstrip("/") + "/redis/synthese/" + urllib.parse.quote(args.site, safe="")
    before = get_json(info_url)
    start = time.perf_counter()
    responses = [get_json(cache_url) for _ in range(args.count)]
    elapsed = time.perf_counter() - start
    after = get_json(info_url)

    hits = (after.get("succes_cache_hits") or 0) - (before.get("succes_cache_hits") or 0)
    misses = (after.get("echecs_cache_misses") or 0) - (before.get("echecs_cache_misses") or 0)
    mongo_before = before.get("requêtes_mongo_cache_depuis_demarrage", 0)
    mongo_after = after.get("requêtes_mongo_cache_depuis_demarrage", 0)
    result = {
        "site": args.site, "requests_identiques": len(responses), "duree_secondes": round(elapsed, 2),
        "cache_responses": {status: sum(1 for r in responses if r.get("cache", "").startswith(status))
                            for status in ("SUCCES", "ECHEC")},
        "redis_info_stats_avant": {"keyspace_hits": before.get("succes_cache_hits"),
                                   "keyspace_misses": before.get("echecs_cache_misses")},
        "redis_info_stats_apres": {"keyspace_hits": after.get("succes_cache_hits"),
                                   "keyspace_misses": after.get("echecs_cache_misses")},
        "hits_delta": hits, "misses_delta": misses,
        "taux_hits_global_info": round(hits / (hits + misses), 4) if hits + misses else None,
        "requetes_mongo_cache_avant": mongo_before, "requetes_mongo_cache_apres": mongo_after,
        "requetes_mongo_cache_delta": mongo_after - mongo_before,
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

"""Tests de bout en bout des générateurs et des validateurs (sans base de données).

  - jeu propre (DEFECT_RATE=0)  : aucun rejet, aucun faux positif ;
  - jeu avec défauts volontaires : chaque défaut injecté est rejeté, et rien d'autre ne l'est.

Lancer :  pytest -q tests
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api" / "loader" / "app"))
import validators  # noqa: E402

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def generate(tmp: Path, defect_rate: float, **extra):
    env = {**os.environ, "DATA_DIR": str(tmp), "REFERENCE_FILE": str(ROOT / "reference" / "reference.json"),
           "DEFECT_RATE": str(defect_rate), **extra}
    subprocess.run([sys.executable, str(ROOT / "scripts" / "run_all.py")], check=True, env=env, capture_output=True)


def validate(tmp: Path):
    ref = json.loads((ROOT / "reference" / "reference.json").read_text(encoding="utf-8"))
    res_pg, valid_pg, ctx = validators.validate_postgresql(ref, tmp / "postgresql", NOW)
    res_mg, valid_mg = validators.validate_mongodb(ctx, tmp / "mongodb")
    res_rd, valid_rd = validators.validate_redis(ctx, tmp / "redis")
    return {"postgresql": res_pg, "mongodb": res_mg, "redis": res_rd}, (valid_pg, valid_mg, valid_rd)


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    d = tmp_path_factory.mktemp("clean")
    generate(d, 0)
    return d, validate(d)


@pytest.fixture(scope="module")
def dirty(tmp_path_factory):
    d = tmp_path_factory.mktemp("dirty")
    generate(d, 0.003)
    return d, validate(d)


def test_clean_dataset_has_no_rejection(clean):
    _, (results, _) = clean
    for ds, files in results.items():
        for name, r in files.items():
            assert r.rejets == 0, f"{ds}/{name}: {dict(r.regles)}"
            assert not r.regles


def test_clean_dataset_volumes(clean):
    _, (results, (pg, mg, rd)) = clean
    assert results["mongodb"]["hives.jsonl"].valides == 400
    assert results["mongodb"]["measures.jsonl"].valides == 400 * 96 * 3
    assert len(pg["utilisateurs"]) == 155 and len(pg["cooperatives"]) == 25 and len(pg["sites"]) == 8
    assert len(mg["inspections"]) > 500


def test_injected_defects_preserve_target_measure_volume(dirty):
    _, (results, (_, mongo, _)) = dirty
    hives = results["mongodb"]["hives.jsonl"]
    measures = results["mongodb"]["measures.jsonl"]
    assert hives.valides == 400
    assert hives.rejets > 0
    assert len(mongo["hives"]) == 400
    assert measures.valides == 400 * 96 * 3
    assert measures.rejets > 0
    assert len(mongo["measures"]) == 400 * 96 * 3


def test_clean_dataset_is_deterministic(clean, tmp_path):
    d, _ = clean
    generate(tmp_path, 0)
    for rel in ("mongodb/hives.jsonl", "postgresql/recoltes.csv", "redis/keys.jsonl"):
        assert (d / rel).read_bytes() == (tmp_path / rel).read_bytes()


def test_every_injected_defect_is_rejected_and_nothing_else(dirty):
    d, (results, _) = dirty
    for ds in ("mongodb", "redis", "postgresql"):
        manifest = json.loads((d / ds / "_defauts_injectes.json").read_text(encoding="utf-8"))["defauts"]
        assert manifest, ds
        expected = {(m["fichier"], m["ligne"]) for m in manifest}
        rejected = {(r.nom, rej["ligne"]) for r in results[ds].values() for rej in r.rejected}
        assert expected - rejected == set(), f"{ds}: défauts non détectés {sorted(expected - rejected)[:5]}"
        assert rejected - expected == set(), f"{ds}: faux positifs {sorted(rejected - expected)[:5]}"


def test_each_defect_kind_triggers_a_rule(dirty):
    d, (results, _) = dirty
    seen = set()
    for r in (x for files in results.values() for x in files.values()):
        seen.update(r.regles)
    for expected in ("position_hors_pays", "telephone_non_conforme_au_pays", "devise_incoherente_avec_le_pays",
                     "humidite_impossible", "doublon_ruche_date", "tag_incoherent_avec_la_zone",
                     "donnee_personnelle_dans_la_cle", "ttl_absent", "type_miel_incompatible_avec_la_zone",
                     "varroa_niveau_hors_echelle", "auteur_inconnu", "position_trop_loin_du_site"):
        assert expected in seen, expected


def test_warnings_are_not_rejections(dirty):
    _, (results, _) = dirty
    assert results["mongodb"]["measures.jsonl"].valides >= 115200 - 400  # les avertissements ne rejettent pas

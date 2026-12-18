"""API de chargement QueenBee : inspecte, valide, puis charge les jeux de données.

Au démarrage (AUTO_LOAD=true) le pipeline complet tourne en tâche de fond ; /ready répond 200
quand le chargement est terminé, ce qui permet à l'API de test de ne démarrer qu'ensuite.
"""
import json
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

import config
import inspect_data
import pipeline


def _auto():
    try:
        pipeline.run_pipeline(reset=False)
    except Exception:  # noqa: BLE001 - déjà journalisé, l'état passe à « erreur »
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    if config.AUTO_LOAD:
        threading.Thread(target=_auto, daemon=True, name="auto-load").start()
    yield


app = FastAPI(
    title="QueenBee - API de chargement",
    description="Inspecte les jeux de données générés, les valide contre le référentiel "
                "(plages réelles, formats par pays, intégrité inter-bases), puis les charge "
                "dans MongoDB, Redis et PostgreSQL.",
    version="1.0.0", lifespan=lifespan)


@app.get("/health", summary="Le processus répond")
def health():
    return {"status": "ok"}


@app.get("/ready", summary="200 seulement quand le chargement est terminé")
def ready():
    if pipeline.STATE["statut"] == "termine":
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": pipeline.STATE["statut"], "etape": pipeline.STATE["etape"],
                                                  "erreur": pipeline.STATE["erreur"]})


@app.get("/status", summary="État du pipeline")
def status():
    return {k: v for k, v in pipeline.STATE.items() if k != "rapport"}


@app.get("/inspect", summary="Inspection : fichiers, volumes, champs, échantillons")
def inspect():
    return inspect_data.inspect_all(config.DATA_DIR)


@app.post("/validate", summary="Valide sans charger")
def validate(online: str = Query(None, pattern="^(auto|true|false)$",
                                 description="vérifications en ligne : auto, true ou false")):
    try:
        report = pipeline.run_pipeline(online_mode=online, load=False)
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return report["validation"]


@app.post("/load", summary="Valide puis charge dans les trois bases (idempotent)")
def load(reset: bool = Query(False, description="vider les données chargées avant (collections, clés, tables)"),
         online: str = Query(None, pattern="^(auto|true|false)$")):
    try:
        return pipeline.run_pipeline(reset=reset, online_mode=online)
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.get("/report", summary="Dernier rapport de chargement")
def report():
    path = config.DATA_DIR / "rapport_chargement.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Aucun rapport : lancer POST /load")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/rejets/{dataset}", summary="Journal des enregistrements rejetés")
def rejets(dataset: str, limit: int = Query(20, ge=1, le=500), regle: str | None = None):
    if dataset not in ("mongodb", "redis", "postgresql"):
        raise HTTPException(status_code=404, detail="dataset inconnu")
    path = config.DATA_DIR / "rejets" / f"{dataset}_rejets.jsonl"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Aucun journal : lancer POST /validate")
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if regle is None or regle in rec["regles"]:
                out.append(rec)
                if len(out) >= limit:
                    break
    return {"dataset": dataset, "affiches": len(out), "rejets": out}

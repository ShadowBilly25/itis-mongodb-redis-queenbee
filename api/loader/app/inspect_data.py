"""Inspection structurelle des trois jeux de données : fichiers, volumes, champs, échantillon.

Ne juge pas la conformité (c'est le rôle de validators.py) : elle vérifie que les fichiers
existent, se lisent, et décrit leur forme.
"""
import csv
import json
from collections import Counter
from pathlib import Path

EXPECTED = {
    "mongodb": ["hives.jsonl", "inspections.jsonl", "measures.jsonl"],
    "redis": ["keys.jsonl"],
    "postgresql": ["pays.csv", "sites.csv", "cooperatives.csv", "utilisateurs.csv", "ruches.csv",
                   "recoltes.csv", "schema.sql"],
}
SAMPLE = 2000  # enregistrements examinés pour dresser l'inventaire des champs


def _type_name(v):
    return type(v).__name__


def _inspect_jsonl(path: Path) -> dict:
    n = bad = 0
    fields, types, sample = Counter(), {}, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            n += 1
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            if sample is None:
                sample = rec
            if n <= SAMPLE and isinstance(rec, dict):
                for k, v in rec.items():
                    fields[k] += 1
                    types.setdefault(k, Counter())[_type_name(v)] += 1
    seen = min(n, SAMPLE)
    return {
        "format": "jsonl", "lignes": n, "lignes_illisibles": bad,
        "champs": {k: {"presence_pct": round(100 * c / seen, 1) if seen else 0,
                       "types": dict(types[k])} for k, c in fields.items()},
        "echantillon": sample,
    }


def _inspect_csv(path: Path) -> dict:
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    return {"format": "csv", "lignes": len(rows), "colonnes": reader.fieldnames,
            "echantillon": rows[0] if rows else None}


def inspect_all(data_dir: Path) -> dict:
    report = {"dossier": str(data_dir), "jeux": {}, "problemes": []}
    for ds, files in EXPECTED.items():
        d = data_dir / ds
        entry = {"fichiers": {}, "meta": {}}
        for name in files:
            p = d / name
            if not p.exists():
                report["problemes"].append(f"{ds}/{name} : fichier absent")
                continue
            info = {"octets": p.stat().st_size}
            try:
                if name.endswith(".jsonl"):
                    info.update(_inspect_jsonl(p))
                elif name.endswith(".csv"):
                    info.update(_inspect_csv(p))
            except (OSError, UnicodeDecodeError, csv.Error) as e:
                report["problemes"].append(f"{ds}/{name} : illisible ({e})")
            if info.get("lignes_illisibles"):
                report["problemes"].append(f"{ds}/{name} : {info['lignes_illisibles']} ligne(s) JSON illisible(s)")
            entry["fichiers"][name] = info
        for meta in sorted(d.glob("_*.json")) if d.exists() else []:
            entry["meta"][meta.name] = meta.stat().st_size
        report["jeux"][ds] = entry
    report["conforme_structure"] = not report["problemes"]
    return report

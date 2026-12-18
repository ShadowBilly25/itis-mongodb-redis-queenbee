"""Generate the one-page cache measurement PDF from rapport_cache_resultat.json."""
import argparse
import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("docs/rapport_cache_resultat.json"))
    parser.add_argument("--output", type=Path, default=Path("docs/rapport_mesure.pdf"))
    args = parser.parse_args()

    result = json.loads(args.input.read_text(encoding="utf-8"))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    document = SimpleDocTemplate(str(args.output), pagesize=A4,
                                 rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)

    story = [
        Paragraph("QueenBee - Mesure du cache Redis", styles["Title"]),
        Spacer(1, 12),
        Paragraph("Mesure reproductible réalisée sur 100 requêtes HTTP identiques.", styles["Normal"]),
        Spacer(1, 12),
        Table([
            ["Indicateur", "Valeur"],
            ["Site", str(result["site"])],
            ["Requêtes identiques", str(result["requests_identiques"])],
            ["Réponses successives", f"{result['cache_responses'].get('SUCCES', 0)} hits / "
                                       f"{result['cache_responses'].get('ECHEC', 0)} miss"],
            ["Delta keyspace_hits", str(result["hits_delta"])],
            ["Delta keyspace_misses", str(result["misses_delta"])],
            ["Taux global", f"{result['taux_hits_global_info'] * 100:.2f} %"],
            ["Delta requêtes MongoDB", str(result["requetes_mongo_cache_delta"])],
            ["Durée", f"{result['duree_secondes']:.2f} s"],
        ], colWidths=[180, 280], style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e78")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef3f8")]),
        ])),
        Spacer(1, 12),
        Paragraph(
            "Ce taux est calculé à partir des deltas Redis INFO stats : "
            "Δhits / (Δhits + Δmisses). Il peut intégrer d'autres opérations Redis "
            "réalisées pendant le scénario.", styles["Normal"]),
    ]
    document.build(story)
    print(args.output)


if __name__ == "__main__":
    main()

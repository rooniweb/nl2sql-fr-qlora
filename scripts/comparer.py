"""Compare plusieurs rapports d'évaluation et affiche un tableau Markdown.

Exemple :
    python scripts/comparer.py base=resultats/rapport_base.json qlora=resultats/rapport_qlora.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nl2sql.evaluation import comparer  # noqa: E402


def main(arguments: list[str]) -> None:
    if not arguments:
        raise SystemExit(__doc__)
    rapports = {}
    for arg in arguments:
        nom, _, chemin = arg.partition("=")
        if not chemin:
            nom, chemin = Path(arg).stem, arg
        rapports[nom] = json.loads(Path(chemin).read_text(encoding="utf-8"))
    jeux = {frozenset(d["id"] for d in r["details"]) for r in rapports.values() if "details" in r}
    if len(jeux) > 1:
        raise SystemExit("Les rapports portent sur des questions différentes. Comparer chaque jeu séparément.")
    print(comparer(rapports))


if __name__ == "__main__":
    main(sys.argv[1:])

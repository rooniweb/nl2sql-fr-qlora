"""Évalue le témoin lexical dans une base temporaire, sans GPU ni téléchargement."""
import argparse
import json
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
from nl2sql import jeu, schema  # noqa: E402
from nl2sql.evaluation import evaluer  # noqa: E402
from nl2sql.garde_fous import executer_securise, normaliser, ouvrir_lecture_seule  # noqa: E402
from nl2sql.lexical import IndexLexical  # noqa: E402


def montrer(base, exemple, voisin):
    print(f"\n{exemple['id']} · {exemple['question']}")
    with closing(ouvrir_lecture_seule(base)) as con:
        for titre, ligne in [("Voisin du train", voisin), ("Référence", exemple)]:
            if ligne is None:
                print("Aucun voisin trouvé.")
                continue
            if ligne is voisin:
                print(f"{titre} · {ligne['question']}")
            resultat = executer_securise(con, ligne["sql"], max_lignes=8)
            print(f"{titre} · SQL\n{ligne['sql']}")
            print("Résultat :", resultat.lignes if resultat.ok else resultat.message)
            if resultat.tronque:
                print("(8 premières lignes)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cas", default="hg-01", help="identifiant à détailler, par défaut hg-01")
    parser.add_argument("--sortie", type=Path, help="dossier des rapports et prédictions")
    args = parser.parse_args()
    train, test = jeu.generer()
    manuel = jeu.lire_jsonl(RACINE / "data" / "hors_gabarits.jsonl")
    exemple = next((e for e in test + manuel if e["id"] == args.cas), None)
    if exemple is None:
        parser.error(f"Cas inconnu : {args.cas}")
    index = IndexLexical(train)
    sql_train = {normaliser(e["sql"]) for e in train}
    print(f"Témoin lexical · {len(train)} exemples · TF-IDF sur CPU")
    with TemporaryDirectory() as dossier:
        base = schema.creer_base(Path(dossier) / "demo.db")
        for nom, exemples in [("test", test), ("hors_gabarits", manuel)]:
            predictions = []
            for e in exemples:
                voisin = index.retrouver(e["question"])
                predictions.append({"id": e["id"], "sql": voisin["sql"] if voisin else "",
                                    "voisin": voisin["id"] if voisin else None})
            rapport = evaluer(base, exemples, {p["id"]: p["sql"] for p in predictions})
            connus = sum(normaliser(e["sql"]) in sql_train for e in exemples)
            print(f"\n{nom} · SQL de référence déjà présents dans le train : {connus}/{len(exemples)}")
            print(f"Exécution : {rapport['justes']}/{rapport['n']} ({rapport['exactitude']} %) · "
                  f"Exact match : {rapport['exact_match']} % · SQL valide : {rapport['sql_valide']} %")
            if args.sortie:
                jeu.ecrire_jsonl(predictions, args.sortie / f"predictions_lexical_{nom}.jsonl")
                (args.sortie / f"rapport_lexical_{nom}.json").write_text(
                    json.dumps(rapport, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        montrer(base, exemple, index.retrouver(exemple["question"]))


if __name__ == "__main__":
    main()

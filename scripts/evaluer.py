"""Évalue un fichier de prédictions JSONL ({"id": ..., "sql": ...}) sur le jeu de test. Exécutable sur CPU.

Exemples :
    python scripts/evaluer.py resultats/predictions_qlora.jsonl --sortie resultats/rapport_qlora.json
    python scripts/evaluer.py --reference          # auto-contrôle du harnais : les requêtes de référence
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nl2sql import jeu  # noqa: E402
from nl2sql.evaluation import evaluer  # noqa: E402

RACINE = Path(__file__).resolve().parents[1]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("predictions", nargs="?", help="fichier JSONL de prédictions")
    p.add_argument("--reference", action="store_true", help="évalue les requêtes de référence (auto-contrôle)")
    p.add_argument("--base", default=str(RACINE / "data" / "telecom_fictif.db"))
    p.add_argument("--test", default=str(RACINE / "data" / "test.jsonl"))
    p.add_argument("--delai", type=float, default=5.0, help="délai maximal par requête, en secondes")
    p.add_argument("--sortie", default=None, help="fichier JSON du rapport")
    p.add_argument("--bootstrap", type=int, default=1000, help="tirages bootstrap des intervalles de confiance à 95 %%")
    a = p.parse_args()
    if not Path(a.base).exists():
        raise SystemExit(f"Base absente : {a.base}. Lancer d'abord : python scripts/preparer_donnees.py")
    test = jeu.lire_jsonl(a.test)
    if a.reference and a.predictions:
        p.error("--reference et un fichier de prédictions sont incompatibles")
    if a.reference:
        preds = {e["id"]: e["sql"] for e in test}
    elif a.predictions:
        attendus = {e["id"] for e in test}
        preds = {}
        for ligne in jeu.lire_jsonl(a.predictions):
            identifiant = ligne["id"]
            if identifiant not in attendus:
                p.error(f"Identifiant hors jeu : {identifiant}. Vérifier --test.")
            if identifiant in preds:
                p.error(f"Prédiction en double : {identifiant}")
            preds[identifiant] = ligne.get("sql", "")
    else:
        p.error("indiquer un fichier de prédictions ou --reference")
    r = evaluer(Path(a.base), test, preds, delai_s=a.delai, n_bootstrap=a.bootstrap)
    ig = r["ic95_gabarit"]
    ic = {cle: f"IC 95 % [{bas} ; {haut}] · par gabarit [{ig[cle][0]} ; {ig[cle][1]}]"
          for cle, (bas, haut) in r["ic95"].items()}
    print(f"Exactitude d'exécution : {r['exactitude']} % ({r['justes']}/{r['n']}) · {ic['exactitude']}")
    print(f"Exact match            : {r['exact_match']} % · {ic['exact_match']}")
    print(f"SQL valide             : {r['sql_valide']} % · {ic['sql_valide']}")
    print(f"Catégories             : {r['categories']}")
    if a.sortie:
        Path(a.sortie).parent.mkdir(parents=True, exist_ok=True)
        Path(a.sortie).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

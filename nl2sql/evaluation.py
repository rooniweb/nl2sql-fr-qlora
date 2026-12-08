"""Harnais d'évaluation NL-to-SQL, exécutable sur CPU.

Trois métriques complémentaires, calculées sur le même jeu de test :

- **exactitude d'exécution** (métrique principale) : la requête prédite renvoie les mêmes lignes que la
  référence ; deux requêtes écrites différemment mais équivalentes sont jugées justes ;
- **exact match** : texte identique à la référence après normalisation (casse hors littéraux, espaces,
  `;` final) ; métrique stricte, utile pour voir si le modèle reproduit le style des références ;
- **taux de SQL valide** : la requête passe les garde-fous et compile sur le schéma (voir `garde_fous`).

La base est ouverte en lecture seule ; chaque requête passe par les garde-fous et a un délai maximal.
"""
from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from nl2sql.garde_fous import executer_securise, normaliser, ouvrir_lecture_seule

def _normaliser(lignes: list[tuple], ordonne: bool) -> list[tuple]:
    def val(v):
        return round(v, 2) if isinstance(v, float) else v
    propres = [tuple(val(v) for v in l) for l in lignes]
    return propres if ordonne else sorted(propres, key=repr)


def executer(con: sqlite3.Connection, sql: str, delai_s: float = 5.0) -> tuple[list[tuple] | None, str | None]:
    """Exécute une requête via les garde-fous. Renvoie (lignes, None) ou (None, message d'erreur)."""
    r = executer_securise(con, sql, delai_s=delai_s)
    if r.ok:
        return r.lignes, None
    prefixe = "requête refusée (lecture seule)" if r.categorie == "refusee" else r.categorie
    return None, f"{prefixe} : {r.message}"


def exact_match(predit: str, reference: str) -> bool:
    return bool(predit) and normaliser(predit) == normaliser(reference)


def _pct(num: int, den: int) -> float:
    return round(100 * num / den, 1) if den else 0.0


def evaluer(base: Path, exemples: list[dict], predictions: dict[str, str], delai_s: float = 5.0) -> dict:
    """`exemples` : jeu de test (id, gabarit, sql) ; `predictions` : id → SQL prédit (absent = vide)."""
    con = ouvrir_lecture_seule(base)
    justes = em = valides = 0
    categories: Counter = Counter()
    details = []
    par_gabarit = defaultdict(lambda: [0, 0])
    try:
        for ex in exemples:
            ref = executer_securise(con, ex["sql"], delai_s=delai_s)
            if not ref.ok:
                raise ValueError(f"Requête de référence invalide ({ex['id']}) : {ref.message}")
            pred = predictions.get(ex["id"], "") or ""
            obtenu = executer_securise(con, pred, delai_s=delai_s)
            ordonne = "order by" in normaliser(ex["sql"])
            ok = obtenu.ok and _normaliser(obtenu.lignes, ordonne) == _normaliser(ref.lignes, ordonne)
            match = exact_match(pred, ex["sql"])
            valide = obtenu.categorie not in ("vide", "refusee", "syntaxe")
            justes += ok
            em += match
            valides += valide
            categories[obtenu.categorie or ("juste" if ok else "resultat_different")] += 1
            par_gabarit[ex["gabarit"]][0] += ok
            par_gabarit[ex["gabarit"]][1] += 1
            details.append({"id": ex["id"], "gabarit": ex["gabarit"], "juste": ok, "exact_match": match,
                            "sql_valide": valide, "categorie": obtenu.categorie,
                            "erreur": None if obtenu.ok else obtenu.message, "sql_predit": pred})
    finally:
        con.close()
    n = len(exemples)
    return {
        "n": n,
        "justes": justes,
        "exactitude": _pct(justes, n),               # exactitude d'exécution (%)
        "exact_match": _pct(em, n),                  # %
        "sql_valide": _pct(valides, n),              # %
        "erreurs_sql": sum(d["erreur"] is not None for d in details),
        "categories": dict(sorted(categories.items())),
        "par_gabarit": {g: _pct(j, t) for g, (j, t) in sorted(par_gabarit.items())},
        "details": details,
    }


def comparer(rapports: dict[str, dict]) -> str:
    """Tableau Markdown comparant plusieurs rapports (ex. {"base": r1, "qlora": r2})."""
    noms = list(rapports)
    lignes = ["| Métrique | " + " | ".join(noms) + " |", "|---|" + "---|" * len(noms)]
    for cle, libelle in [("exactitude", "Exactitude d'exécution (%)"), ("exact_match", "Exact match (%)"),
                         ("sql_valide", "SQL valide (%)"), ("erreurs_sql", "Requêtes en erreur"), ("n", "Questions")]:
        lignes.append(f"| {libelle} | " + " | ".join(str(rapports[n].get(cle, "—")) for n in noms) + " |")
    gabarits = sorted(set().union(*(r.get("par_gabarit", {}) for r in rapports.values())))
    if gabarits:
        lignes += ["", "| Gabarit | " + " | ".join(noms) + " |", "|---|" + "---|" * len(noms)]
        for g in gabarits:
            lignes.append(f"| {g} | " + " | ".join(str(rapports[n].get("par_gabarit", {}).get(g, "—")) for n in noms) + " |")
    return "\n".join(lignes)

"""Harnais d'évaluation NL-to-SQL, exécutable sur CPU.

Trois métriques complémentaires, calculées sur le même jeu de test :

- **exactitude d'exécution** (métrique principale) : la requête prédite renvoie les mêmes lignes que la
  référence ; deux requêtes écrites différemment mais équivalentes sont jugées justes ;
- **exact match** : texte identique à la référence après normalisation (casse hors littéraux, espaces,
  `;` final) ; métrique stricte, utile pour voir si le modèle reproduit le style des références ;
- **taux de SQL valide** : la requête passe les garde-fous et compile sur le schéma (voir `garde_fous`).

Chaque métrique est accompagnée d'un intervalle de confiance à 95 % (bootstrap percentile sur les
questions) et d'un second, plus prudent, qui rééchantillonne les gabarits entiers ; la comparaison de
deux modèles donne l'écart d'exactitude apparié, question par question, avec ses deux intervalles.

La base est ouverte en lecture seule ; chaque requête passe par les garde-fous et a un délai maximal.
"""
from __future__ import annotations

import random
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from nl2sql.garde_fous import executer_securise, normaliser, ouvrir_lecture_seule

# Métrique du rapport → champ booléen correspondant dans `details`.
CHAMPS_DETAIL = {"exactitude": "juste", "exact_match": "exact_match", "sql_valide": "sql_valide"}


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


def _arrondi(x: float) -> float:
    return round(x, 1) + 0.0                          # + 0.0 : évite d'afficher « -0.0 »


def intervalle_bootstrap(valeurs: list, n_tirages: int = 1000, niveau: float = 0.95,
                         graine: int = 0, groupes: list | None = None) -> list[float]:
    """Intervalle de confiance percentile (bootstrap) de la moyenne de `valeurs`, en % ([bas, haut]).

    Les questions sont rééchantillonnées avec remise `n_tirages` fois ; la graine fixe rend le calcul
    reproductible. Sur des réussites (True / False), on obtient l'intervalle d'un taux ; sur des écarts
    appariés (-1, 0, 1), celui de la différence entre deux modèles, en points.

    `groupes` (facultatif, même longueur que `valeurs`) : groupe de chaque question, en pratique son
    gabarit. Ce sont alors les groupes entiers qui sont rééchantillonnés (bootstrap par grappes) : les
    questions d'un même gabarit, corrélées, ne comptent plus comme des observations indépendantes, et
    l'intervalle est plus prudent. Des groupes d'une seule question redonnent le bootstrap simple.
    """
    if n_tirages < 1 or not 0 < niveau < 1:
        raise ValueError("n_tirages doit être ≥ 1 et niveau compris strictement entre 0 et 1")
    n = len(valeurs)
    if groupes is not None and len(groupes) != n:
        raise ValueError("groupes doit avoir la même longueur que valeurs")
    if not n:
        return [0.0, 0.0]
    rnd = random.Random(graine)
    if groupes is None:
        moyennes = sorted(sum(rnd.choices(valeurs, k=n)) / n for _ in range(n_tirages))
    else:
        grappes: dict = {}                            # groupe → [somme des valeurs, nombre de questions]
        for v, g in zip(valeurs, groupes):
            s = grappes.setdefault(g, [0, 0])
            s[0] += v
            s[1] += 1
        sommes = list(grappes.values())
        moyennes = []
        for _ in range(n_tirages):
            tirage = rnd.choices(sommes, k=len(sommes))
            moyennes.append(sum(s for s, _ in tirage) / sum(c for _, c in tirage))
        moyennes.sort()
    queue = (1 - niveau) / 2
    bas = moyennes[min(n_tirages - 1, round(queue * n_tirages))]
    haut = moyennes[max(0, round((1 - queue) * n_tirages) - 1)]
    return [_arrondi(100 * bas), _arrondi(100 * haut)]


def ecart_apparie(a: dict, b: dict, champ: str = "juste", n_tirages: int = 1000, graine: int = 0,
                  par_gabarit: bool = False) -> dict | None:
    """Écart b − a (en points de %) sur les mêmes questions, avec son intervalle de confiance à 95 %.

    Le bootstrap rééchantillonne les questions, pas chaque modèle séparément : la variabilité commune
    (questions faciles ou difficiles pour les deux modèles) s'annule. Avec `par_gabarit=True`, ce sont
    les gabarits entiers qui sont rééchantillonnés (intervalle plus prudent). Renvoie None si l'un des
    rapports n'a pas de `details` (ou pas de gabarit par question quand `par_gabarit` est demandé) ou
    s'ils ne portent pas exactement sur les mêmes questions.
    """
    da = {d["id"]: d[champ] for d in a.get("details", [])}
    db = {d["id"]: d[champ] for d in b.get("details", [])}
    if not da or da.keys() != db.keys():
        return None
    groupes = None
    if par_gabarit:
        gabarits = {d["id"]: d.get("gabarit") for d in a.get("details", [])}
        if None in gabarits.values():
            return None
        groupes = [gabarits[i] for i in da]
    ecarts = [int(db[i]) - int(da[i]) for i in da]
    return {"ecart": _arrondi(100 * sum(ecarts) / len(ecarts)),
            "ic95": intervalle_bootstrap(ecarts, n_tirages=n_tirages, graine=graine, groupes=groupes)}


def evaluer(base: Path, exemples: list[dict], predictions: dict[str, str], delai_s: float = 5.0,
            n_bootstrap: int = 1000) -> dict:
    """`exemples` : jeu de test (id, gabarit, sql) ; `predictions` : id → SQL prédit (absent = vide).

    `n_bootstrap` : nombre de tirages pour les intervalles de confiance à 95 % (clés `ic95`, bootstrap
    sur les questions, et `ic95_gabarit`, bootstrap par gabarit, du rapport).
    """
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
    gabarits = [d["gabarit"] for d in details]
    return {
        "n": n,
        "justes": justes,
        "exactitude": _pct(justes, n),               # exactitude d'exécution (%)
        "exact_match": _pct(em, n),                  # %
        "sql_valide": _pct(valides, n),              # %
        "ic95": {cle: intervalle_bootstrap([d[champ] for d in details], n_tirages=n_bootstrap)
                 for cle, champ in CHAMPS_DETAIL.items()},   # [bas, haut] en %, bootstrap sur les questions
        "ic95_gabarit": {cle: intervalle_bootstrap([d[champ] for d in details], n_tirages=n_bootstrap,
                                                   groupes=gabarits)
                         for cle, champ in CHAMPS_DETAIL.items()},   # idem, gabarits entiers rééchantillonnés
        "erreurs_sql": sum(d["erreur"] is not None for d in details),
        "categories": dict(sorted(categories.items())),
        "par_gabarit": {g: _pct(j, t) for g, (j, t) in sorted(par_gabarit.items())},
        "details": details,
    }


def _valeur(rapport: dict, cle: str) -> str:
    """Valeur d'une métrique, suivie de son intervalle de confiance entre crochets s'il est disponible."""
    ic = rapport.get("ic95", {}).get(cle)
    return f"{rapport.get(cle, '—')} [{ic[0]} ; {ic[1]}]" if ic else str(rapport.get(cle, "—"))


def comparer(rapports: dict[str, dict]) -> str:
    """Tableau Markdown comparant plusieurs rapports (ex. {"base": r1, "qlora": r2}).

    Le premier rapport sert de référence pour l'écart d'exactitude apparié, affiché quand les rapports
    contiennent le détail par question (ce que produisent `evaluer` et `scripts/evaluer.py`) : une ligne
    avec l'intervalle du bootstrap sur les questions, une autre avec celui du bootstrap par gabarit.
    """
    noms = list(rapports)
    lignes = ["| Métrique | " + " | ".join(noms) + " |", "|---|" + "---|" * len(noms)]
    for cle, libelle in [("exactitude", "Exactitude d'exécution (%)"), ("exact_match", "Exact match (%)"),
                         ("sql_valide", "SQL valide (%)"), ("erreurs_sql", "Requêtes en erreur"), ("n", "Questions")]:
        lignes.append(f"| {libelle} | " + " | ".join(_valeur(rapports[n], cle) for n in noms) + " |")
    reference = noms[0] if noms else None
    avec_ecart = False
    for par_gabarit, titre in [(False, f"Écart d'exactitude vs {reference} (points)"),
                               (True, f"Écart vs {reference}, IC par gabarit (points)")]:
        ecarts = {n: ecart_apparie(rapports[reference], rapports[n], par_gabarit=par_gabarit) for n in noms[1:]}
        if any(ecarts.values()):
            avec_ecart = True
            cellules = ["—"] + [f"{e['ecart']:+.1f} [{e['ic95'][0]:+.1f} ; {e['ic95'][1]:+.1f}]" if e else "—"
                                for e in ecarts.values()]
            lignes.append(f"| {titre} | " + " | ".join(cellules) + " |")
    if any("ic95" in r for r in rapports.values()) or avec_ecart:
        lignes += ["", "Entre crochets : intervalle de confiance à 95 % (bootstrap sur les questions, apparié pour "
                       "l'écart ; « IC par gabarit » : gabarits entiers rééchantillonnés, plus prudent)."]
    gabarits = sorted(set().union(*(r.get("par_gabarit", {}) for r in rapports.values())))
    if gabarits:
        lignes += ["", "| Gabarit | " + " | ".join(noms) + " |", "|---|" + "---|" * len(noms)]
        for g in gabarits:
            lignes.append(f"| {g} | " + " | ".join(str(rapports[n].get("par_gabarit", {}).get(g, "—")) for n in noms) + " |")
    return "\n".join(lignes)

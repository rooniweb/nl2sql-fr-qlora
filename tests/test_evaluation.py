import json
import subprocess
import sys
from pathlib import Path

import pytest

from nl2sql import jeu, schema
from nl2sql.evaluation import comparer, ecart_apparie, evaluer, exact_match, intervalle_bootstrap

RACINE = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> Path:
    return schema.creer_base(tmp_path_factory.mktemp("db") / "t.db")


@pytest.fixture(scope="module")
def test_set():
    return jeu.generer()[1]


def test_metriques_reference(base, test_set):
    r = evaluer(base, test_set, {e["id"]: e["sql"] for e in test_set})
    assert (r["exactitude"], r["exact_match"], r["sql_valide"], r["erreurs_sql"]) == (100.0, 100.0, 100.0, 0)
    assert r["categories"] == {"juste": len(test_set)}
    assert r["ic95"] == {"exactitude": [100.0, 100.0], "exact_match": [100.0, 100.0], "sql_valide": [100.0, 100.0]}
    assert r["ic95_gabarit"] == r["ic95"]


def test_intervalle_bootstrap_reproductible_et_encadrant():
    valeurs = [True] * 30 + [False] * 10                  # taux observé : 75 %
    bas, haut = intervalle_bootstrap(valeurs)
    assert intervalle_bootstrap(valeurs) == [bas, haut]    # graine fixe
    assert 60.0 <= bas < 75.0 < haut <= 90.0
    bas1, haut1 = intervalle_bootstrap(valeurs, graine=1)  # une autre graine encadre toujours le taux observé
    assert 60.0 <= bas1 < 75.0 < haut1 <= 90.0


def test_intervalle_bootstrap_se_resserre_avec_plus_de_questions():
    petit = intervalle_bootstrap([True] * 30 + [False] * 10)
    grand = intervalle_bootstrap([True] * 300 + [False] * 100)
    assert grand[1] - grand[0] < petit[1] - petit[0]


def test_intervalle_bootstrap_cas_limites():
    assert intervalle_bootstrap([True] * 12) == [100.0, 100.0]
    assert intervalle_bootstrap([False] * 12) == [0.0, 0.0]
    assert intervalle_bootstrap([]) == [0.0, 0.0]
    with pytest.raises(ValueError):
        intervalle_bootstrap([True], n_tirages=0)
    with pytest.raises(ValueError):
        intervalle_bootstrap([True], niveau=1.0)


def test_bootstrap_par_gabarit_sans_regroupement_egal_au_bootstrap_simple():
    valeurs = [True] * 30 + [False] * 10
    assert intervalle_bootstrap(valeurs, groupes=list(range(40))) == intervalle_bootstrap(valeurs)


def test_bootstrap_par_gabarit_plus_prudent_si_questions_correlees():
    # 10 gabarits de 8 questions ; toutes les questions d'un gabarit réussissent ou échouent ensemble
    groupes = [g for g in range(10) for _ in range(8)]
    valeurs = [g < 6 for g in groupes]                    # taux observé : 60 %
    simple = intervalle_bootstrap(valeurs)
    grappes = intervalle_bootstrap(valeurs, groupes=groupes)
    assert grappes == intervalle_bootstrap(valeurs, groupes=groupes)      # graine fixe
    assert grappes[0] < simple[0] < 60.0 < simple[1] < grappes[1]
    with pytest.raises(ValueError):
        intervalle_bootstrap(valeurs, groupes=groupes[:-1])


def test_ecart_apparie_par_gabarit(base, test_set):
    gabarits = sorted({e["gabarit"] for e in test_set})
    pairs = set(gabarits[::2])
    a = evaluer(base, test_set, {e["id"]: e["sql"] if e["gabarit"] in pairs else "SELECT 1" for e in test_set})
    b = evaluer(base, test_set, {e["id"]: e["sql"] for e in test_set})
    simple, grappes = ecart_apparie(a, b), ecart_apparie(a, b, par_gabarit=True)
    assert grappes["ecart"] == simple["ecart"] > 0
    assert 0.0 < grappes["ic95"][0] < simple["ic95"][0] < simple["ecart"] < simple["ic95"][1] < grappes["ic95"][1]
    assert a["ic95_gabarit"]["exactitude"][0] < a["ic95"]["exactitude"][0]
    sans_gabarit = {"details": [{k: v for k, v in d.items() if k != "gabarit"} for d in a["details"]]}
    assert ecart_apparie(sans_gabarit, b, par_gabarit=True) is None
    assert ecart_apparie(sans_gabarit, b) is not None


def test_ecart_apparie_entre_deux_modeles(base, test_set):
    ex = test_set[:40]
    moitie = evaluer(base, ex, {e["id"]: e["sql"] if i % 2 else "SELECT 1" for i, e in enumerate(ex)})
    parfait = evaluer(base, ex, {e["id"]: e["sql"] for e in ex})
    gain = ecart_apparie(moitie, parfait)
    assert gain["ecart"] == 50.0
    assert 0.0 < gain["ic95"][0] < 50.0 < gain["ic95"][1] <= 100.0      # gain significativement positif
    assert ecart_apparie(parfait, moitie)["ecart"] == -50.0
    assert ecart_apparie(parfait, parfait) == {"ecart": 0.0, "ic95": [0.0, 0.0]}
    autre = evaluer(base, test_set[40:50], {})
    assert ecart_apparie(moitie, autre) is None                       # questions différentes : pas d'écart
    assert ecart_apparie({"n": 1}, parfait) is None                    # rapport sans détails


def test_tableau_affiche_intervalles_et_ecart(base, test_set):
    ex = test_set[:40]
    moitie = evaluer(base, ex, {e["id"]: e["sql"] if i % 2 else "SELECT 1" for i, e in enumerate(ex)})
    parfait = evaluer(base, ex, {e["id"]: e["sql"] for e in ex})
    t = comparer({"base": moitie, "qlora": parfait})
    lo, hi = moitie["ic95"]["exactitude"]
    assert f"| Exactitude d'exécution (%) | 50.0 [{lo} ; {hi}] | 100.0 [100.0 ; 100.0] |" in t
    gain = ecart_apparie(moitie, parfait)
    assert (f"| Écart d'exactitude vs base (points) | — | +50.0 "
            f"[{gain['ic95'][0]:+.1f} ; {gain['ic95'][1]:+.1f}] |") in t
    prudent = ecart_apparie(moitie, parfait, par_gabarit=True)
    assert (f"| Écart vs base, IC par gabarit (points) | — | +50.0 "
            f"[{prudent['ic95'][0]:+.1f} ; {prudent['ic95'][1]:+.1f}] |") in t
    assert "intervalle de confiance à 95 %" in t


def test_exact_match_plus_strict_que_l_execution(base, test_set):
    ex = next(e for e in test_set if e["gabarit"] == "clients_region")
    region = ex["sql"].split("'")[1]
    r = evaluer(base, [ex], {ex["id"]: f"select count(id) from clients c where c.region = '{region}'"})
    assert r["exactitude"] == 100.0 and r["exact_match"] == 0.0 and r["sql_valide"] == 100.0


def test_exact_match_tolere_casse_et_espaces():
    assert exact_match("select  COUNT(*) from clients", "SELECT COUNT(*) FROM clients;")
    assert not exact_match("", "SELECT 1")


def test_categories_d_erreurs(base, test_set):
    ex = test_set[:5]
    preds = {
        ex[0]["id"]: "",                                  # vide
        ex[1]["id"]: "DROP TABLE clients",                # refusée
        ex[2]["id"]: "SELECT colonne_absente FROM clients",  # syntaxe / schéma
        ex[3]["id"]: "SELECT 1",                          # valide mais faux
        ex[4]["id"]: ex[4]["sql"],                        # juste
    }
    r = evaluer(base, ex, preds)
    assert r["categories"] == {"juste": 1, "refusee": 1, "resultat_different": 1, "syntaxe": 1, "vide": 1}
    assert r["justes"] == 1 and r["erreurs_sql"] == 3
    assert r["sql_valide"] == 40.0                        # 2 requêtes valides sur 5


def test_prediction_absente_comptee_comme_vide(base, test_set):
    r = evaluer(base, test_set[:2], {})
    assert r["categories"] == {"vide": 2} and r["sql_valide"] == 0.0


def test_reference_invalide_signalee(base):
    with pytest.raises(ValueError, match="référence invalide"):
        evaluer(base, [{"id": "x", "gabarit": "g", "sql": "DELETE FROM clients"}], {})


def test_tableau_de_comparaison():
    a = {"n": 2, "exactitude": 50.0, "exact_match": 0.0, "sql_valide": 100.0, "erreurs_sql": 0, "par_gabarit": {"g1": 50.0}}
    b = {"n": 2, "exactitude": 100.0, "exact_match": 50.0, "sql_valide": 100.0, "erreurs_sql": 0, "par_gabarit": {"g1": 100.0}}
    t = comparer({"base": a, "qlora": b})
    assert "| Exactitude d'exécution (%) | 50.0 | 100.0 |" in t
    assert "| g1 | 50.0 | 100.0 |" in t


def test_cli_evaluer_et_comparer(tmp_path):
    """Chaîne CPU complète : base + jeu → prédictions → rapport → comparaison."""
    subprocess.run([sys.executable, str(RACINE / "scripts" / "preparer_donnees.py")], check=True, capture_output=True)
    test = jeu.lire_jsonl(RACINE / "data" / "test.jsonl")
    preds = tmp_path / "preds.jsonl"
    jeu.ecrire_jsonl([{"id": e["id"], "sql": e["sql"] if i % 2 else "SELECT 1"} for i, e in enumerate(test)], preds)
    rapport = tmp_path / "rapport.json"
    sortie = subprocess.run([sys.executable, str(RACINE / "scripts" / "evaluer.py"), str(preds), "--sortie", str(rapport)],
                            check=True, capture_output=True, text=True).stdout
    assert "Exactitude d'exécution" in sortie and "Exact match" in sortie and "IC 95 %" in sortie
    assert "par gabarit" in sortie
    r = json.loads(rapport.read_text(encoding="utf-8"))
    assert r["justes"] == len(test) // 2
    assert r["ic95"]["exactitude"][0] < r["exactitude"] < r["ic95"]["exactitude"][1]
    assert r["ic95_gabarit"]["exactitude"][0] < r["exactitude"] < r["ic95_gabarit"]["exactitude"][1]
    tableau = subprocess.run([sys.executable, str(RACINE / "scripts" / "comparer.py"), f"a={rapport}", f"b={rapport}"],
                             check=True, capture_output=True, text=True).stdout
    assert tableau.startswith("| Métrique | a | b |")
    assert "| Écart d'exactitude vs a (points) | — | +0.0 [+0.0 ; +0.0] |" in tableau
    assert "| Écart vs a, IC par gabarit (points) | — | +0.0 [+0.0 ; +0.0] |" in tableau

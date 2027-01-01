import json
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from nl2sql import jeu, schema
from nl2sql.evaluation import evaluer
from nl2sql.garde_fous import executer_securise, normaliser, ouvrir_lecture_seule
from nl2sql.lexical import IndexLexical

RACINE = Path(__file__).resolve().parents[1]
MANUEL = jeu.lire_jsonl(RACINE / "data/hors_gabarits.jsonl")


def test_separation_des_jeux():
    train, test = jeu.generer()
    assert len(MANUEL) == len({e["id"] for e in MANUEL}) == 12
    for cle, normalisation in [("id", str), ("question", str.casefold), ("sql", normaliser)]:
        assert {normalisation(e[cle]) for e in MANUEL}.isdisjoint(
            normalisation(e[cle]) for e in train + test
        )
    connus = {normaliser(e["sql"]) for e in train}
    assert sum(normaliser(e["sql"]) in connus for e in test) == 136


@pytest.mark.parametrize("graine", [42, 73])
def test_references_et_solde_dakar(tmp_path, graine):
    base = schema.creer_base(tmp_path / "fictive.db", graine=graine)
    with closing(ouvrir_lecture_seule(base)) as con:
        for ex in MANUEL:
            resultat = executer_securise(con, ex["sql"])
            assert resultat.ok and resultat.lignes, ex["id"]
        # Calcul indépendant du solde, y compris les factures sans aucun versement.
        impayes = dict(con.execute("""
            SELECT f.id, f.montant FROM factures f JOIN comptes co ON co.id = f.compte_id
            JOIN clients c ON c.id = co.client_id WHERE c.region = 'Dakar' AND f.statut = 'Impayee'
        """))
        versements = sum(m for i, m in con.execute("SELECT facture_id, montant FROM paiements") if i in impayes)
        assert versements > 0
        solde = sum(impayes.values()) - versements
        assert con.execute(MANUEL[0]["sql"]).fetchone() == (solde,)
        if graine == 42:
            assert solde == 17_203_491


def test_voisin_lexical():
    lignes = [{"question": "Payer à Thiès"}, {"question": "Dakar"}, {"question": "DAKAR"}]
    index = IndexLexical(lignes)
    assert index.retrouver("Dakar ?") is lignes[1]
    assert index.retrouver("THIÈS") is lignes[0]
    assert index.retrouver("xyz") is None
    with pytest.raises(ValueError):
        IndexLexical([])


def script(nom, *args):
    return subprocess.run([sys.executable, RACINE / "scripts" / nom, *args], text=True, capture_output=True)


def test_demo_cpu_et_rapports(tmp_path):
    demo = script("demo.py", "--sortie", tmp_path)
    assert demo.returncode == 0, demo.stderr
    assert "17203491" in demo.stdout and "6125220" in demo.stdout
    rapports = [tmp_path / f"rapport_lexical_{nom}.json" for nom in ("test", "hors_gabarits")]
    for fichier, n, justes in zip(rapports, (138, 12), (95, 0)):
        r = json.loads(fichier.read_text(encoding="utf-8"))
        assert (r["n"], r["justes"], r["sql_valide"]) == (n, justes, 100)
    erreur = script("comparer.py", *rapports)
    assert erreur.returncode and "questions différentes" in erreur.stderr


@pytest.mark.parametrize("identifiant, motif", [("hors-jeu", "hors jeu"), ("hg-01", "en double")])
def test_predictions_incoherentes(tmp_path, identifiant, motif):
    base = schema.creer_base(tmp_path / "base.db", n_clients=10)
    preds = tmp_path / "preds.jsonl"
    jeu.ecrire_jsonl([{"id": identifiant, "sql": "SELECT 1"}] * 2, preds)
    r = script("evaluer.py", preds, "--base", base, "--test", RACINE / "data/hors_gabarits.jsonl")
    assert r.returncode and motif in r.stderr


def test_notebook_sur_cpu_avec_predictions_simulees(tmp_path, monkeypatch):
    """Teste le parcours des deux jeux et l'export sans installer de dépendance GPU."""
    nb = json.loads((RACINE / "notebooks/finetune_qlora.ipynb").read_text(encoding="utf-8"))
    codes = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    for code in codes:
        if not code.startswith("%pip"):
            compile(code, "notebook", "exec")
    monkeypatch.chdir(tmp_path)
    Path("resultats").mkdir()
    train, test = jeu.generer()
    env = dict(jeu=jeu, evaluer=evaluer, Path=Path, json=json, time=time, sys=sys,
               BASE=schema.creer_base(tmp_path / "base.db"), train=train, test=test[:2], manuel=MANUEL,
               model=None, trainer=SimpleNamespace(model=SimpleNamespace(config=SimpleNamespace())),
               torch=SimpleNamespace(cuda=SimpleNamespace(get_device_name=lambda _: "simulation")),
               MODELE="simulation", revision="test", duree_entrainement=0, stats=SimpleNamespace(training_loss=0))
    monkeypatch.setitem(sys.modules, "google.colab", None)
    for code in codes:
        if code.startswith("def generer_sql"):
            exec(code, env)
            env["generer_sql"] = lambda model, questions: ["SELECT 1"] * len(questions)
        elif code.startswith(("res_base =", "trainer.model.config", "from importlib.metadata", "from zipfile")):
            exec(code, env)
    with ZipFile("resultats_nl2sql.zip") as archive:
        assert len(archive.namelist()) == 9
        synthese = json.loads(archive.read("resultats/resultats.json"))
        assert synthese["base"]["n"] == synthese["qlora"]["n"] == 2
        assert synthese["hors_gabarits"]["base"]["n"] == synthese["hors_gabarits"]["qlora"]["n"] == 12

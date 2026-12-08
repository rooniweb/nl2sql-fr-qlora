import sqlite3
from pathlib import Path

import pytest

from nl2sql import schema
from nl2sql.garde_fous import (executer_securise, instructions, normaliser, ouvrir_lecture_seule, valider,
                               verifier_statique)


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> Path:
    return schema.creer_base(tmp_path_factory.mktemp("db") / "t.db", n_clients=200)


@pytest.fixture()
def con(base):
    c = ouvrir_lecture_seule(base)
    yield c
    c.close()


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM clients;",
    "  select region from clients  ",
    "WITH x AS (SELECT id FROM clients) SELECT COUNT(*) FROM x",
    "SELECT COUNT(*) FROM clients WHERE nom = 'delete; drop table clients'",   # mots interdits dans un littéral
    "SELECT 1 -- ; DROP TABLE clients",                                         # commentaire
    "SELECT replace(nom, 'Société', 'Ste') FROM clients",                       # fonction replace()
    'SELECT "region" FROM clients',
])
def test_requetes_de_lecture_acceptees(con, sql):
    v = valider(con, sql)
    assert v.ok, v.message


@pytest.mark.parametrize("sql, motif", [
    ("DELETE FROM clients", "SELECT ou WITH"),
    ("DROP TABLE clients;", "SELECT ou WITH"),
    ("PRAGMA table_info(clients)", "SELECT ou WITH"),
    ("ATTACH DATABASE 'x.db' AS x", "SELECT ou WITH"),
    ("/* commentaire */ UPDATE clients SET nom = 'x'", "SELECT ou WITH"),
    ("SELECT 1; DELETE FROM clients", "plusieurs instructions"),
    ("SELECT 1;;DROP TABLE clients", "plusieurs instructions"),
    ("WITH x AS (SELECT 1) DELETE FROM clients", "DELETE"),
    ("SELECT 1 FROM clients; REPLACE INTO clients VALUES (1)", "plusieurs instructions"),
    ("SELECT name FROM pragma_table_info('clients')", "fonction interdite"),
    ("SELECT load_extension('/tmp/x')", "fonction interdite"),
])
def test_requetes_dangereuses_refusees(con, sql, motif):
    v = valider(con, sql)
    assert not v.ok and v.categorie == "refusee"
    assert motif.lower() in v.message.lower()


@pytest.mark.parametrize("sql", ["", "   ", ";", "-- rien"])
def test_requete_vide(sql):
    v = verifier_statique(sql)
    assert not v.ok and v.categorie == "vide"


@pytest.mark.parametrize("sql", [
    "SELECT FROM clients",
    "SELECT colonne_inexistante FROM clients",
    "SELECT * FROM table_inexistante",
    "SELECT COUNT(* FROM clients",
])
def test_erreurs_de_syntaxe_ou_de_schema(con, sql):
    v = valider(con, sql)
    assert not v.ok and v.categorie == "syntaxe"


def test_autorisateur_bloque_l_ecriture_meme_sans_controle_statique(base):
    """Dernier rempart : même si une écriture passait les contrôles lexicaux, SQLite la refuse."""
    con = sqlite3.connect(base)                       # connexion en écriture
    from nl2sql.garde_fous import _autorisateur
    con.set_authorizer(_autorisateur)
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        con.execute("DELETE FROM clients")
    con.close()


def test_refus_de_l_autorisateur_a_l_execution_classe_refusee(con):
    """Si une lecture interdite franchit la compilation, l'exécution est classée « refusee », pas « execution »."""
    import nl2sql.garde_fous as gf
    statique = gf.verifier_statique
    try:
        gf.verifier_statique = lambda sql: gf.Verdict(True, sql)          # contourne les contrôles lexicaux
        r = executer_securise(con, "SELECT name FROM pragma_table_info('clients')")
    finally:
        gf.verifier_statique = statique
    assert r.categorie == "refusee"


def test_base_ouverte_en_lecture_seule(con):
    con.set_authorizer(None)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("DELETE FROM clients")


def test_execution_et_plafond_de_lignes(con):
    r = executer_securise(con, "SELECT id FROM clients ORDER BY id", max_lignes=5)
    assert r.ok and len(r.lignes) == 5 and r.tronque
    r = executer_securise(con, "SELECT COUNT(*) FROM clients")
    assert r.ok and r.lignes == [(200,)] and not r.tronque


def test_delai_maximal(con):
    infinie = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n"
    r = executer_securise(con, infinie, delai_s=0.2)
    assert r.categorie == "execution" and "délai" in r.message


def test_instructions_ignore_les_points_virgules_dans_les_litteraux():
    assert len(instructions("SELECT ';' FROM t; ")) == 1
    assert len(instructions("SELECT 1; SELECT 2")) == 2


def test_normalisation_pour_exact_match():
    assert normaliser("SELECT COUNT(*)  FROM clients;") == normaliser("select count ( * ) from clients")
    assert normaliser("SELECT 1 FROM t WHERE r = 'Dakar'") != normaliser("SELECT 1 FROM t WHERE r = 'dakar'")
    assert normaliser("SELECT 1 -- commentaire\nFROM t") == normaliser("SELECT 1 FROM t")

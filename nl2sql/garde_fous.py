"""Garde-fous appliqués à toute requête générée avant (et pendant) son exécution.

Défense en profondeur, du moins coûteux au plus strict :

1. analyse lexicale (chaînes, identifiants entre guillemets et commentaires ignorés) ;
2. une seule instruction, qui commence par SELECT ou WITH ;
3. aucun mot-clé d'écriture ou d'administration (INSERT, PRAGMA, ATTACH…) hors littéraux ;
4. validation syntaxique et de schéma par SQLite lui-même (`EXPLAIN`, compilation sans exécution) ;
5. à l'exécution : autorisateur SQLite qui n'accepte que la lecture, base ouverte en lecture seule,
   délai maximal et plafond de lignes renvoyées.

Les étapes 1 à 3 ne dépendent d'aucune base ; l'étape 4 demande une connexion.
"""
from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

MOTS_INTERDITS = frozenset({
    "insert", "update", "delete", "drop", "alter", "create", "attach", "detach", "pragma",
    "replace", "vacuum", "reindex", "analyze", "begin", "commit", "rollback", "savepoint", "release",
    "upsert", "truncate", "grant", "revoke",
})

# Fonctions à effet de bord ou d'accès au système de fichiers (extensions SQLite courantes).
FONCTIONS_INTERDITES = frozenset({"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"})

# Actions SQLite autorisées par l'autorisateur : lecture uniquement.
_ACTIONS_LECTURE = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
if hasattr(sqlite3, "SQLITE_RECURSIVE"):
    _ACTIONS_LECTURE.add(sqlite3.SQLITE_RECURSIVE)

_JETON = re.compile(
    r"""
    (?P<espace>\s+)
  | (?P<commentaire>--[^\n]*|/\*.*?(?:\*/|\Z))
  | (?P<chaine>'(?:[^']|'')*'?)
  | (?P<ident>"(?:[^"]|"")*"?|`[^`]*`?|\[[^\]]*\]?)
  | (?P<nombre>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+)
  | (?P<mot>[A-Za-z_][A-Za-z0-9_$]*)
  | (?P<ponct>\|\||<=|>=|<>|!=|==|<<|>>|.)
    """,
    re.S | re.X,
)


@dataclass(frozen=True)
class Jeton:
    type: str
    texte: str


@dataclass(frozen=True)
class Verdict:
    """Résultat de la validation. `categorie` vaut None si la requête est acceptée."""
    ok: bool
    sql: str
    categorie: str | None = None   # 'vide', 'refusee', 'syntaxe'
    message: str | None = None


def jetons(sql: str) -> list[Jeton]:
    """Découpe une requête en jetons significatifs (sans espaces ni commentaires)."""
    return [Jeton(m.lastgroup, m.group()) for m in _JETON.finditer(sql or "")
            if m.lastgroup not in ("espace", "commentaire")]


def instructions(sql: str) -> list[list[Jeton]]:
    """Regroupe les jetons par instruction (séparateur `;` hors chaînes et commentaires)."""
    groupes, courant = [], []
    for j in jetons(sql):
        if j.type == "ponct" and j.texte == ";":
            if courant:
                groupes.append(courant)
            courant = []
        else:
            courant.append(j)
    if courant:
        groupes.append(courant)
    return groupes


def normaliser(sql: str) -> str:
    """Forme canonique pour l'exact match : casse ignorée hors littéraux, espaces et `;` final neutralisés."""
    morceaux = []
    for j in jetons(sql):
        morceaux.append(j.texte if j.type == "chaine" else j.texte.lower())
    while morceaux and morceaux[-1] == ";":
        morceaux.pop()
    return " ".join(morceaux)


def verifier_statique(sql: str) -> Verdict:
    """Étapes 1 à 3 : contrôles indépendants de la base."""
    texte = (sql or "").strip()
    if not texte:
        return Verdict(False, texte, "vide", "aucune requête")
    groupes = instructions(texte)
    if not groupes:
        return Verdict(False, texte, "vide", "aucune requête")
    if len(groupes) > 1:
        return Verdict(False, texte, "refusee", "plusieurs instructions")
    premier = groupes[0][0]
    if premier.type != "mot" or premier.texte.lower() not in ("select", "with"):
        return Verdict(False, texte, "refusee", "seules les requêtes SELECT ou WITH sont autorisées")
    seq = groupes[0]
    for i, j in enumerate(seq):
        if j.type != "mot" or j.texte.lower() not in MOTS_INTERDITS:
            continue
        # replace(...) est aussi une fonction de chaîne inoffensive
        suivant = seq[i + 1].texte if i + 1 < len(seq) else ""
        if j.texte.lower() == "replace" and suivant == "(":
            continue
        return Verdict(False, texte, "refusee", f"mot-clé interdit : {j.texte.upper()}")
    for j in seq:
        mot = j.texte.lower()
        if j.type == "mot" and (mot in FONCTIONS_INTERDITES or mot.startswith("pragma_")):
            return Verdict(False, texte, "refusee", f"fonction interdite : {j.texte}")
    return Verdict(True, texte)


def _autorisateur(action, *_):
    return sqlite3.SQLITE_OK if action in _ACTIONS_LECTURE else sqlite3.SQLITE_DENY


def ouvrir_lecture_seule(base: Path | str) -> sqlite3.Connection:
    """Connexion SQLite en lecture seule (mode=ro) avec l'autorisateur de lecture installé."""
    con = sqlite3.connect(f"file:{Path(base)}?mode=ro", uri=True, check_same_thread=False)
    con.set_authorizer(_autorisateur)
    return con


def valider(con: sqlite3.Connection, sql: str) -> Verdict:
    """Étapes 1 à 4 : contrôles statiques puis compilation par SQLite (sans exécuter la requête)."""
    v = verifier_statique(sql)
    if not v.ok:
        return v
    con.set_authorizer(_autorisateur)
    try:
        con.execute("EXPLAIN " + v.sql).fetchall()
    except sqlite3.DatabaseError as e:
        if "not authorized" in str(e).lower():
            return Verdict(False, v.sql, "refusee", f"refusée par l'autorisateur : {e}")
        return Verdict(False, v.sql, "syntaxe", f"{type(e).__name__}: {e}")
    return v


@dataclass(frozen=True)
class Execution:
    lignes: list[tuple] | None
    categorie: str | None = None    # None, 'vide', 'refusee', 'syntaxe', 'execution'
    message: str | None = None
    tronque: bool = False

    @property
    def ok(self) -> bool:
        return self.categorie is None


def executer_securise(con: sqlite3.Connection, sql: str, delai_s: float = 5.0,
                      max_lignes: int | None = None) -> Execution:
    """Valide puis exécute une requête en lecture seule, avec délai maximal et plafond de lignes optionnel."""
    v = valider(con, sql)
    if not v.ok:
        return Execution(None, v.categorie, v.message)
    fin = time.monotonic() + delai_s
    con.set_progress_handler(lambda: 1 if time.monotonic() > fin else 0, 10_000)
    try:
        cur = con.execute(v.sql)
        if max_lignes is None:
            return Execution(cur.fetchall())
        lignes = cur.fetchmany(max_lignes + 1)
        return Execution(lignes[:max_lignes], tronque=len(lignes) > max_lignes)
    except sqlite3.Error as e:
        message = str(e).lower()
        if "interrupted" in message:
            return Execution(None, "execution", f"délai dépassé ({delai_s} s)")
        if "not authorized" in message:
            return Execution(None, "refusee", f"refusée par l'autorisateur : {e}")
        return Execution(None, "execution", f"{type(e).__name__}: {e}")
    finally:
        con.set_progress_handler(None, 0)

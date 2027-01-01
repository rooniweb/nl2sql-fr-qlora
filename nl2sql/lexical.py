"""Témoin sans LLM : retrouver une question du train et recopier son SQL."""
import re
from collections import Counter
from math import log, sqrt


def _trigrammes(texte: str) -> Counter:
    texte = " " + " ".join(re.findall(r"\w+", texte.casefold())) + " "
    return Counter(texte[i:i + 3] for i in range(len(texte) - 2))


class IndexLexical:
    """TF-IDF de caractères et similarité cosinus. Seul le train définit le vocabulaire."""

    def __init__(self, train: list[dict]):
        if not train:
            raise ValueError("Jeu d'entraînement vide")
        self.train = train
        comptes = [_trigrammes(e["question"]) for e in train]
        frequences = Counter(t for c in comptes for t in c)
        self.idf = {t: 1 + log((1 + len(train)) / (1 + n)) for t, n in frequences.items()}
        self.vecteurs = [self._vecteur(c) for c in comptes]

    def _vecteur(self, comptes: Counter) -> dict[str, float]:
        poids = {t: n * self.idf[t] for t, n in comptes.items() if t in self.idf}
        norme = sqrt(sum(x * x for x in poids.values()))
        return {t: x / norme for t, x in poids.items()}

    def retrouver(self, question: str) -> dict | None:
        """Le premier voisin du train départage les ex æquo. Aucun recouvrement → abstention."""
        cible = self._vecteur(_trigrammes(question))
        if not cible:
            return None
        scores = (sum(x * v.get(t, 0) for t, x in cible.items()) for v in self.vecteurs)
        i, _ = max(enumerate(scores), key=lambda paire: paire[1])
        return self.train[i]

# NL2SQL-FR — Fine-tuning QLoRA d'un LLM open source pour le NL-to-SQL en français

[![Ouvrir dans Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/rooniweb/nl2sql-fr-qlora/blob/main/notebooks/finetune_qlora.ipynb) ![tests](https://github.com/rooniweb/nl2sql-fr-qlora/actions/workflows/tests.yml/badge.svg)

Un petit modèle open source (**Qwen2.5-Coder-1.5B-Instruct**) affiné en **QLoRA** pour traduire des questions métier posées en français en requêtes SQL, sur le SI commercial d'un opérateur télécom **fictif**. L'objectif : mesurer ce que le fine-tuning apporte, par rapport au même modèle sans affinage, sur des formulations qu'il n'a jamais vues.

> Toutes les données sont **100 % fictives** et générées par le code du dépôt.

## Pourquoi ce projet

En entreprise, une assistante NL-to-SQL doit connaître le modèle de données et ses pièges métier : ici, *une facture appartient à un compte, pas directement à un client*. Le prompting d'un grand modèle généraliste coûte cher à chaque requête et envoie le schéma à un fournisseur externe. Un petit modèle affiné sur les questions du métier peut tourner en local, à coût fixe.

## Architecture

![Architecture de NL2SQL-FR](docs/schema-architecture.svg)

<sub>Schéma modifiable : ouvrir <code>docs/schema-architecture.excalidraw</code> sur <a href="https://excalidraw.com">excalidraw.com</a>.</sub>

## Démarche

| Étape | Ce qui est fait | Fichier |
| --- | --- | --- |
| Données | Base SQLite fictive (clients, comptes, factures, paiements, boutiques), générée de façon déterministe | `nl2sql/schema.py` |
| Labellisation | 28 gabarits de questions métier, 4 formulations chacun, requête SQL de référence ; 1 272 exemples d'entraînement, 138 de test | `nl2sql/jeu.py` |
| Généralisation | La 4ᵉ formulation de chaque gabarit est **réservée au test** : le modèle est évalué sur des tournures jamais vues | `tests/test_projet.py` |
| Fine-tuning | QLoRA : modèle chargé en 4 bits (nf4), adaptateurs LoRA r = 16 sur toutes les projections, 2 époques, perte calculée sur la seule requête SQL (PEFT + TRL) | `notebooks/finetune_qlora.ipynb` |
| Évaluation | **Exactitude d'exécution** (on compare les résultats des requêtes, pas leur texte), **exact match** normalisé, **taux de SQL valide**, chacun avec un **intervalle de confiance à 95 %** (bootstrap sur les questions, et par gabarit, plus prudent), catégories d'erreurs, détail par gabarit ; exécutable sur CPU | `nl2sql/evaluation.py` |
| Garde-fous | Une seule instruction `SELECT`/`WITH`, mots-clés et fonctions interdits (hors littéraux et commentaires), compilation SQLite, autorisateur lecture seule, base en `mode=ro`, délai maximal, plafond de lignes | `nl2sql/garde_fous.py` |
| Comparaison | Tableau Markdown modèle de base vs modèle affiné, global et par gabarit, avec l'**écart d'exactitude apparié** (mêmes questions) et ses deux intervalles de confiance : on voit si le gain dépasse le hasard de l'échantillon | `scripts/comparer.py` |

## Résultats

**Pas encore mesurés.** Le notebook n'a pas encore été exécuté sur GPU : aucun score de modèle n'est publié à ce jour. Il produira `resultats/resultats.json` et un rapport par modèle (exactitude d'exécution, exact match, SQL valide avec leurs intervalles de confiance à 95 % par question et par gabarit, erreurs, temps par question, détail par gabarit), ainsi que l'écart d'exactitude apparié entre les deux modèles, qui seront reportés ici tels quels. `resultats.json` consignera aussi le GPU et les versions des bibliothèques utilisées.

Seul contrôle disponible aujourd'hui : l'auto-contrôle du harnais (`python scripts/evaluer.py --reference`), qui vérifie que les requêtes de référence obtiennent 100 % sur les trois métriques (intervalles [100 ; 100]). Ce n'est pas un résultat de modèle.

## Lancer le projet

```bash
pip install -r requirements.txt
python scripts/preparer_donnees.py      # base fictive + jeu train/test
pytest -q                               # vérifie le jeu de données et l'évaluation
```

Entraînement et évaluation : ouvrir `notebooks/finetune_qlora.ipynb` dans Google Colab (GPU T4 gratuit) ou Kaggle, puis tout exécuter. Compter 30 à 45 minutes.

Évaluer un fichier de prédictions (`{"id": ..., "sql": ...}` par ligne), sur CPU, puis comparer deux modèles :

```bash
python scripts/evaluer.py --reference                                   # auto-contrôle du harnais
python scripts/evaluer.py resultats/predictions_base.jsonl  --sortie resultats/rapport_base.json
python scripts/evaluer.py resultats/predictions_qlora.jsonl --sortie resultats/rapport_qlora.json
python scripts/comparer.py base=resultats/rapport_base.json qlora=resultats/rapport_qlora.json
```

Chaque rapport contient deux jeux d'intervalles de confiance à 95 % (bootstrap à graine fixe, 1 000 tirages par défaut, réglable avec `--bootstrap`) : `ic95` rééchantillonne les questions ; `ic95_gabarit` rééchantillonne les gabarits entiers, ce qui est plus prudent car les questions d'un même gabarit sont corrélées. Le tableau de `comparer.py` prend le premier rapport comme référence et ajoute les lignes « Écart d'exactitude vs base (points) », calculée question par question, et « Écart vs base, IC par gabarit (points) ».

## Roadmap

Le cadrage produit et l'architecture technique sont décrits dans :

- [`docs/PRD.md`](docs/PRD.md) — problème, utilisateurs, exigences MoSCoW, critères d'acceptation, métriques, jalons ;
- [`docs/TRD.md`](docs/TRD.md) — architecture données → entraînement → évaluation → inférence, hyperparamètres QLoRA, protocole d'évaluation, sécurité des requêtes, reproductibilité, risques.

| Jalon | Contenu | Statut |
| --- | --- | --- |
| J0 | Base fictive, jeu de données, exactitude d'exécution, notebook QLoRA, CI | Livré |
| J1 | Garde-fous SQL, exact match, taux de SQL valide, comparaison, CLI, tests | Livré |
| J2 | Exécution du notebook sur GPU et publication des rapports | Prévu |
| J3 | Model card fondée sur les résultats mesurés | Prévu |
| J4 | Script de prédiction et API d'inférence FastAPI derrière les garde-fous | Prévu |
| J5 | Intervalles de confiance à 95 % (bootstrap par question et par gabarit) sur les métriques et sur l'écart base / affiné : **livré** · jeu de test manuel hors gabarits : prévu | En cours |

## Stack

Python · PyTorch · Hugging Face Transformers · PEFT (LoRA / QLoRA) · TRL (SFT) · bitsandbytes · SQLite · pytest · GitHub Actions

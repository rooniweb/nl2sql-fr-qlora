![NL2SQL-FR • Du français aux requêtes SQL • QLoRA sur Qwen2.5-Coder 1.5B • Relations entre clients, comptes, factures et paiements](docs/nl2sql.svg)

[**English**](docs/README.en.md) · [Démo CPU](#démo-cpu) · [Notebook Colab ↗](https://colab.research.google.com/github/rooniweb/nl2sql-fr-qlora/blob/eca9d254f6256c4546417536e4bbcd4a3436d897/notebooks/finetune_qlora.ipynb) · [Architecture](#architecture) · [Tests](https://github.com/rooniweb/nl2sql-fr-qlora/actions/workflows/tests.yml) · [Licence MIT](LICENSE)

# Quand le SQL donne le mauvais solde

> À Dakar, quel solde reste à recouvrer sur les factures impayées après déduction des versements reçus ?

La requête associée à la question la plus proche donne **6 125 220 FCFA**. Elle s’exécute sans erreur, mais elle couvre uniquement le **mobile** et ignore les paiements partiels. Pour répondre à la question, il faut inclure toutes les offres et déduire les versements reçus.

| Calcul sur la base télécom fictive | Montant |
|---|---:|
| Factures au statut impayé à Dakar | 17 811 853 FCFA |
| Versements déjà reçus sur ces factures | − 608 362 FCFA |
| **Solde à recouvrer** | **17 203 491 FCFA** |

**Le fine-tuning QLoRA aide-t-il Qwen2.5-Coder-1.5B-Instruct à faire cette distinction ?** Pour le mesurer, le notebook compare le même modèle avant et après adaptation. Les données sont entièrement synthétiques.

<details>
<summary><strong>Voir le SQL de référence et le rôle des jointures</strong></summary>

Une facture appartient à un compte. Le compte permet de retrouver la région du client. La sous-requête additionne les versements par facture pour éviter de compter plusieurs fois son montant. Le `LEFT JOIN` conserve les factures sans paiement.

```sql
SELECT SUM(f.montant - COALESCE(p.verse, 0)) AS solde
FROM factures f
JOIN comptes co ON co.id = f.compte_id
JOIN clients c ON c.id = co.client_id
LEFT JOIN (
    SELECT facture_id, SUM(montant) AS verse
    FROM paiements
    GROUP BY facture_id
) p ON p.facture_id = f.id
WHERE c.region = 'Dakar' AND f.statut = 'Impayee';
```

[Cas hg-01 et onze autres questions métier](data/hors_gabarits.jsonl) · [Contrôle indépendant du solde](tests/test_lab.py)

</details>

## Démo CPU

Avec Python 3.12, ces commandes sélectionnent la révision testée et lancent la démonstration sans clé API, GPU ou bibliothèque externe.

```bash
git clone https://github.com/rooniweb/nl2sql-fr-qlora.git
cd nl2sql-fr-qlora
git checkout --detach eca9d254f6256c4546417536e4bbcd4a3436d897
python scripts/demo.py
```

Le script crée une base SQLite temporaire, évalue les deux jeux puis affiche le cas de Dakar. Pour examiner les décalages entre mois de facturation et mois de paiement, lancer `python scripts/demo.py --cas hg-07`. Ajouter `--sortie sorties/demo` pour conserver les prédictions et les rapports JSON.

## Résultats sur CPU

Le [témoin lexical](nl2sql/lexical.py) compare les questions par similarité cosinus sur des trigrammes de caractères pondérés par TF-IDF. Il recopie le SQL du voisin le plus proche, sans générer de nouvelle requête.

| Jeu de test | SQL déjà vus à l’entraînement | SQL valides | Résultats corrects | Exact match |
|---|---:|---:|---:|---:|
| [Reformulations](data/test.jsonl) | 136/138 | 100 % | **95/138 · 68,8 %** | 68,8 % |
| [Hors gabarits](data/hors_gabarits.jsonl) | 0/12 | 100 % | **0/12 · 0 %** | 0 % |

Sur les 138 reformulations, l’intervalle à 95 % de l’exactitude par bootstrap des 28 gabarits va de **52,2 à 84,9 %**. Les 12 cas complémentaires explorent le recouvrement, le portefeuille client, le calendrier et les classements. Leur petit nombre invite à examiner chaque erreur.

**Qwen de base et Qwen + QLoRA** restent à mesurer sur GPU. Les chiffres ci-dessus décrivent uniquement la recherche lexicale.

## Fine-tuning et évaluation

[![Ouvrir le notebook dans Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/rooniweb/nl2sql-fr-qlora/blob/eca9d254f6256c4546417536e4bbcd4a3436d897/notebooks/finetune_qlora.ipynb) **[Lire le notebook sur GitHub](notebooks/finetune_qlora.ipynb)**

1. Dans une session Colab neuve, sélectionner un GPU et exécuter les cellules dans l’ordre. Le notebook mesure d’abord Qwen sur les deux jeux.
2. L’entraînement utilise **1 272 exemples**, deux époques et des adaptateurs LoRA de rang 16. Le modèle est chargé en 4 bits NF4. La perte porte sur la réponse SQL.
3. Le notebook réévalue le modèle adapté avec les mêmes questions et paramètres de génération. L’archive `resultats_nl2sql.zip` contient la synthèse, quatre rapports et quatre fichiers de prédictions. L’adaptateur est à récupérer séparément dans `sorties/adaptateur_lora/`.

<details>
<summary><strong>Recalculer les métriques et comparer les modèles sur CPU</strong></summary>

Depuis la racine du dépôt, extraire l’archive en conservant son dossier `resultats/`. La préparation régénère la base fictive et les deux fichiers de données générés.

```bash
python -m pip install -r requirements.txt
python scripts/preparer_donnees.py
python -m pytest -q
python scripts/evaluer.py --reference
python scripts/evaluer.py --reference --test data/hors_gabarits.jsonl
```

L’option `--reference` vérifie que les requêtes de référence obtiennent 100 % face à elles-mêmes. Pour évaluer des prédictions, fournir une ligne JSON par question avec les clés `id` et `sql`.

```bash
python scripts/evaluer.py resultats/predictions_base.jsonl --sortie resultats/rapport_base.json
python scripts/evaluer.py resultats/predictions_qlora.jsonl --sortie resultats/rapport_qlora.json
python scripts/comparer.py base=resultats/rapport_base.json qlora=resultats/rapport_qlora.json
python scripts/comparer.py base=resultats/rapport_base_hors_gabarits.json qlora=resultats/rapport_qlora_hors_gabarits.json
```

Pour recalculer un rapport hors gabarits, passer `--test data/hors_gabarits.jsonl` à `evaluer.py`. Le premier rapport sert de référence pour l’écart apparié. Les intervalles sont calculés par question et par groupe avec 1 000 tirages par défaut (`--bootstrap`). Ils ne couvrent pas la variabilité entre entraînements.

</details>

## Architecture

![Génération des données, entraînement QLoRA et évaluation par exécution](docs/schema-architecture.svg)

| Étape | Choix technique |
|---|---|
| [Base fictive](nl2sql/schema.py) et [questions](nl2sql/jeu.py) | Cinq tables SQLite, données déterministes, quatrième formulation de chaque gabarit réservée au test |
| [Prompt](nl2sql/prompts.py) | Même schéma et mêmes règles métier pour les deux modèles |
| [Garde-fous](nl2sql/garde_fous.py) | Une instruction de lecture, compilation SQLite, autorisateur, base en lecture seule, délai et plafond de lignes configurable |
| [Évaluation](nl2sql/evaluation.py) | Comparaison des résultats, du SQL normalisé et du taux de SQL valide, avec détail par question |

Une requête incorrecte peut produire le bon résultat par hasard sur une base donnée. Les deux jeux utilisent le même schéma. La généralisation à un autre système d’information reste à évaluer.

**Suite du projet** · Mesurer l’écart QLoRA sur GPU, analyser les erreurs, publier une fiche du modèle puis intégrer l’inférence à une API.

[Objectifs et jalons](docs/PRD.md) · [Protocole technique](docs/TRD.md) · [Schéma modifiable](docs/schema-architecture.excalidraw)

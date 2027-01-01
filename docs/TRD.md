# TRD — NL2SQL-FR : architecture technique

| | |
|---|---|
| Statut du document | Version 1.3 — janvier 2027 (deux jeux de test et témoin lexical) |
| Documents liés | [PRD](PRD.md) · [README](../README.md) |

> **Livré** = présent dans le dépôt et testé ; **Prévu** = non réalisé. Aucune valeur de métrique n'est donnée ici : les résultats ne proviendront que de `resultats/` après exécution.

## 1. Vue d'ensemble

![Architecture de NL2SQL-FR](schema-architecture.svg)

<sub>Même schéma que le README ; source modifiable : ouvrir <code>docs/schema-architecture.excalidraw</code> sur <a href="https://excalidraw.com">excalidraw.com</a>.</sub>

Flux : `schema.py` génère la base fictive (graine fixe) et `jeu.py` le jeu train / test, chaque requête de référence étant exécutée à la préparation ; `prompts.py` assemble système + schéma + question ; le notebook génère de façon gloutonne les prédictions du modèle de base, entraîne l'adaptateur LoRA, puis génère celles du modèle adapté (`predictions_*.jsonl`) ; chaque requête passe par `garde_fous.py` avant que `evaluation.py` produise `rapport_*.json`, comparés par `comparer.py`. L'API d'inférence (prévue) réutilisera les mêmes garde-fous sur une base en lecture seule.

| Module | Rôle | Statut |
|---|---|---|
| `nl2sql/schema.py` | DDL et génération déterministe de la base SQLite fictive | Livré |
| `nl2sql/lexical.py`, `scripts/demo.py` | Témoin TF-IDF, audit du recouvrement SQL, démonstration sur CPU | Livré |
| `nl2sql/jeu.py` | Gabarits question → SQL, génération train / test, E/S JSONL | Livré |
| `nl2sql/prompts.py` | Message système, format SFT prompt/completion, extraction du SQL d'une réponse | Livré |
| `nl2sql/garde_fous.py` | Validation et exécution sécurisée des requêtes | Livré (J1) |
| `nl2sql/evaluation.py` | Métriques, intervalles de confiance bootstrap (par question et par gabarit), écart apparié, rapport, tableau de comparaison | Livré (J1 ; intervalles J5) |
| `scripts/preparer_donnees.py` | Base + jeux de données + contrôle des références | Livré |
| `scripts/evaluer.py` | Évaluation d'un fichier de prédictions (ou `--reference`), nombre de tirages bootstrap réglable (`--bootstrap`) | Livré (J1) |
| `scripts/comparer.py` | Tableau Markdown entre plusieurs rapports, avec écart d'exactitude apparié par rapport au premier (intervalle par question et par gabarit) | Livré (J1 ; écart J5) |
| `notebooks/finetune_qlora.ipynb` | Évaluation du modèle de base, entraînement QLoRA, évaluation de l'adaptateur | Livré, non exécuté |
| `scripts/predire.py`, `api/` | Prédiction hors notebook, API FastAPI | Prévu (J4) |

## 2. Données

### 2.1 Base fictive

SI commercial générique : `boutiques`, `clients`, `comptes`, `factures`, `paiements`. Le DDL complet (avec commentaires de colonnes) est dans `nl2sql/schema.py` et est injecté tel quel dans le prompt. Piège métier volontaire : `factures.compte_id` → `comptes.client_id` → `clients.id` (pas de lien direct facture → client). Génération par `random.Random(42)` : 1 500 clients par défaut, 10 mois de facturation.

### 2.2 Jeu question → SQL

- 28 gabarits ; chacun a 4 formulations françaises, une requête SQL de référence paramétrée et des domaines de valeurs (région, mois, offre…).
- **Train** : formulations 1 à 3 × valeurs × préfixes de surface (« Peux-tu me dire : »…), environ 54 exemples par gabarit, dédupliqués. 1 272 exemples.
- **Test** : formulation 4 uniquement, au plus 8 combinaisons de valeurs par gabarit. 138 exemples, tous les gabarits représentés. Après normalisation, 136 SQL de référence figurent déjà dans le train.
- **Hors gabarits** (`data/hors_gabarits.jsonl`) regroupe 12 cas fixes de recouvrement, portefeuille, calendrier et classement. Le champ `gabarit` indique ici une famille de trois cas. Aucun SQL normalisé de ce jeu ne figure dans les deux jeux générés. Le notebook produit des rapports suffixés `_hors_gabarits` et une synthèse séparée sous `hors_gabarits` dans `resultats.json`. Avec quatre familles seulement, interpréter les cas individuellement.

**Témoin lexical.** La commande `python scripts/demo.py` utilise les fréquences des trigrammes de caractères sur les questions en minuscules, après normalisation de la ponctuation et des espaces. Les poids sont les occurrences multipliées par `1 + log((1 + N) / (1 + df))`, où N est la taille du train et df le nombre de questions du train contenant le trigramme. Les vecteurs sont normalisés en norme L2. Le premier maximum de similarité cosinus désigne le voisin dont on recopie le SQL. Sans trigramme commun, le système s’abstient. Les étiquettes du test servent uniquement au calcul des métriques.
- Graine `7` ; le test `test_jeu_deterministe` garantit que la génération est stable.
- Chaque requête de référence est exécutée à la préparation : elle doit réussir et renvoyer un résultat non vide.

Format JSONL (une ligne par exemple) :

```json
{"id": "clients_region-test-1", "gabarit": "clients_region", "question": "Quel est le nombre total de clients situés à Ziguinchor ?", "sql": "SELECT COUNT(*) AS nb_clients FROM clients WHERE region = 'Ziguinchor';"}
```

Format SFT (TRL, conversationnel *prompt / completion*) : `prompt` = [système (règles + DDL), utilisateur (question)], `completion` = [assistant (SQL)]. La perte ne porte que sur la complétion.

Format des prédictions attendu par le harnais : `{"id": "...", "sql": "..."}` par ligne ; un identifiant absent est compté comme une prédiction vide.

## 3. Modèle et entraînement

### 3.1 Choix du modèle

**Qwen2.5-Coder-1.5B-Instruct** :

- modèle instruct orienté code, déjà exposé au SQL, avec un gabarit de conversation ;
- taille compatible avec un GPU T4 16 Go en 4 bits, y compris pour l'entraînement ;
- licence ouverte permettant l'usage et la redistribution d'un adaptateur (à vérifier sur la fiche du modèle avant publication) ;
- même modèle pour la référence et l'adaptation : la comparaison isole l'effet du fine-tuning.

### 3.2 Hyperparamètres QLoRA (tels que définis dans le notebook)

| Paramètre | Valeur |
|---|---|
| Quantification | 4 bits NF4, double quantification, calcul en bf16 (fp16 si non supporté) |
| LoRA | r = 16, alpha = 32, dropout = 0,05 |
| Modules ciblés | `q_proj`, `k_proj`, `v_proj`, `o_proj`, `gate_proj`, `up_proj`, `down_proj` |
| Époques | 2 |
| Lot | 8 par appareil × accumulation 2 (lot effectif 16) |
| Taux d'apprentissage | 2e-4, planification cosinus, échauffement 3 % |
| Longueur maximale | 1 024 jetons |
| Perte | Complétion uniquement |
| Divers | gradient checkpointing, graine 42, pas de sauvegarde intermédiaire |
| Génération (évaluation) | gloutonne (`do_sample=False`), 200 nouveaux jetons max, lot de 8, padding à gauche |

Le notebook contrôle la longueur des séquences du train et exige que TRL accepte `completion_only_loss` et `max_length`. Il vérifie la présence de jetons masqués et supervisés sur le premier exemple. Dans un nouveau clone, il fixe la révision du code de données et d’évaluation. Une copie existante conserve sa révision.

## 4. Protocole d'évaluation

1. Générer les prédictions du modèle de base puis du modèle adapté séparément sur `test.jsonl` et `hors_gabarits.jsonl`, avec le même prompt et les mêmes paramètres de génération.
2. Extraire le SQL de chaque réponse (`extraire_sql` : bloc ```sql, texte autour, première instruction).
3. Pour chaque exemple, exécuter la référence et la prédiction via les garde-fous, sur la base ouverte en `mode=ro`, délai de 5 s par requête.
4. Calculer :
   - **exactitude d'exécution** : multisets de lignes égaux (liste ordonnée si la référence contient `ORDER BY`), flottants arrondis à 2 décimales, noms de colonnes ignorés ;
   - **exact match** : égalité des formes normalisées (jetons ; casse ignorée hors littéraux de chaîne ; espaces et commentaires ignorés ; `;` final retiré) ;
   - **SQL valide** : requête non vide, acceptée par les garde-fous et compilée par SQLite ;
   - **catégories** : `juste`, `resultat_different`, `vide`, `refusee`, `syntaxe`, `execution` ;
   - ventilation par gabarit.
5. Intervalles de confiance à 95 % (`intervalle_bootstrap`) : bootstrap percentile, 1 000 tirages avec remise des questions de test (réglable), graine 0, bornes aux rangs 2,5 % et 97,5 % des moyennes rééchantillonnées ; enregistrés dans la clé `ic95` du rapport pour l'exactitude, l'exact match et le taux de SQL valide. La clé `ic95_gabarit` donne les mêmes intervalles par bootstrap par grappes : à chaque tirage, les 28 gabarits entiers sont tirés avec remise et le taux vaut réussites / questions des gabarits tirés (les gabarits comptent de 1 à 8 questions de test).
6. Comparer les rapports (`scripts/comparer.py`). Le premier rapport sert de référence ; si les deux rapports contiennent le détail des mêmes questions, `ecart_apparie` calcule l'écart d'exactitude question par question (−1, 0 ou +1) et son intervalle de confiance en rééchantillonnant les questions : la difficulté propre à chaque question, commune aux deux modèles, s'annule, ce qui rend généralement l'intervalle de l'écart plus étroit que la comparaison de deux intervalles indépendants. Avec `par_gabarit=True`, ce sont les gabarits entiers qui sont rééchantillonnés ; `comparer.py` affiche les deux intervalles. Le notebook enregistre ces écarts dans `resultats.json` (clés `ecart_exactitude` et `ecart_exactitude_gabarit`).

Auto-contrôle : `python scripts/evaluer.py --reference` doit donner 100 % sur les trois métriques ; c'est un test du harnais, pas un résultat de modèle.

Limites connues du protocole :

- l'exactitude d'exécution peut accepter une requête fausse qui renvoie par hasard le bon résultat sur cette base (atténuation prévue : plusieurs bases générées avec des graines différentes) ;
- les colonnes sont comparées par position, pas par nom ;
- le test partage les gabarits du train : il mesure la généralisation aux **formulations**, pas aux **nouveaux types de questions** (les 12 cas hors gabarits explorent cette seconde capacité sur le même schéma) ;
- les intervalles de confiance ne traduisent que la variabilité due à l'échantillon de questions, pas celle de l'entraînement (graine, versions des bibliothèques) ;
- le bootstrap sur les questions (`ic95`) les traite comme indépendantes, alors que les questions d'un même gabarit (8 au plus) sont corrélées : ces intervalles sont probablement un peu trop étroits. Le rapport fournit donc aussi `ic95_gabarit`, plus prudent ; avec seulement 28 gabarits de tailles inégales, cet intervalle reste lui-même approximatif. Si les deux divergent nettement, c'est l'intervalle par gabarit qu'il faut retenir.

## 5. Sécurité des requêtes

Défense en profondeur dans `nl2sql/garde_fous.py`, du contrôle le moins coûteux au plus strict :

| Couche | Contrôle | Catégorie en cas d'échec |
|---|---|---|
| 1 | Analyse lexicale : littéraux, identifiants entre guillemets et commentaires sont isolés, donc ni un `;` ni un mot-clé placé dans une chaîne ne trompe les contrôles suivants | — |
| 2 | Requête non vide, **une seule instruction**, premier mot `SELECT` ou `WITH` | `vide` / `refusee` |
| 3 | Aucun mot-clé d'écriture ou d'administration (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `ATTACH`, `DETACH`, `PRAGMA`, `REPLACE` hors fonction `replace()`, `VACUUM`, transactions…) ; aucune fonction à effet de bord (`load_extension`, `readfile`, `writefile`, `pragma_*`) | `refusee` |
| 4 | Compilation par SQLite (`EXPLAIN`) sans exécution : syntaxe, tables et colonnes | `syntaxe` |
| 5 | **Autorisateur SQLite** : seules les actions SELECT, READ, FUNCTION et RECURSIVE sont permises, à la compilation comme à l'exécution | `refusee` |
| 6 | Base ouverte en `mode=ro` (le moteur refuse toute écriture même si les couches précédentes étaient contournées) | `execution` |
| 7 | Délai maximal (gestionnaire de progression SQLite) et plafond de lignes optionnel (`max_lignes`) | `execution` |

Les couches 5 et 6 sont indépendantes de l'analyse lexicale : un contournement des couches 1 à 3 ne suffit pas à écrire en base. Chaque couche est couverte par `tests/test_garde_fous.py`.

Pour l'API prévue (J4) : mêmes garde-fous, plafond de lignes obligatoire, journalisation de la question et de la requête (sans données de résultat), aucune donnée réelle.

## 6. Reproductibilité

| Élément | Mécanisme |
|---|---|
| Données | Graines fixes (base : 42, jeu : 7) ; fichiers JSONL versionnés ; la base est régénérée, pas versionnée |
| Évaluation | Bibliothèque standard Python uniquement ; exécutable sur CPU ; bootstrap à graine fixe (mêmes rapports = mêmes intervalles) ; CI GitHub Actions (Python 3.12) |
| Entraînement | Notebook unique, graine 42, versions minimales des bibliothèques indiquées ; GPU utilisé et versions installées (Python, torch, transformers, peft, trl, bitsandbytes, accelerate, datasets) enregistrés dans `resultats.json` (clé `versions`) |
| Résultats | `resultats/resultats.json`, `rapport_{base,qlora}.json`, `predictions_{base,qlora}.jsonl` : recalculables sur CPU à partir des prédictions |

Le non-déterminisme résiduel de l'entraînement sur GPU (noyaux CUDA, versions de bibliothèques) peut faire varier légèrement les scores d'une exécution à l'autre ; le notebook consigne donc les versions effectivement installées avec les résultats (clé `versions` de `resultats.json`), pour aider à expliquer un écart entre deux exécutions.

## 7. Commandes

```bash
pip install -r requirements.txt
python scripts/preparer_donnees.py
pytest -q
python scripts/evaluer.py --reference
python scripts/evaluer.py resultats/predictions_qlora.jsonl --sortie resultats/rapport_qlora.json
python scripts/comparer.py base=resultats/rapport_base.json qlora=resultats/rapport_qlora.json
```

## 8. Risques techniques

| Risque | Probabilité | Impact | Atténuation |
|---|---|---|---|
| Surapprentissage des gabarits (le modèle récite) | Moyenne | Scores non transposables | Formulations de test réservées ; jeu manuel hors gabarits (J5) |
| Faux positifs de l'exactitude d'exécution | Moyenne | Score surestimé | Exact match en complément ; évaluation multi-bases prévue |
| Incompatibilités de versions TRL / PEFT / bitsandbytes | Élevée | Notebook en échec | Filtrage des arguments de `SFTConfig` ; consigner les versions |
| Mémoire GPU insuffisante | Faible | Entraînement impossible | Modèle 1,5 B en 4 bits, gradient checkpointing, lot ajustable |
| Contournement des garde-fous lexicaux | Faible | Requête non désirée | Autorisateur SQLite + base en lecture seule, indépendants du lexique |
| Requête coûteuse (produit cartésien, récursion) | Moyenne | Blocage | Délai maximal et plafond de lignes |
| Prompt contenant le schéma complet trop long pour de grandes bases | Faible ici | Troncature | Hors périmètre ; sélection de schéma à étudier si la base grandit |

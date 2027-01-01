# PRD — NL2SQL-FR : génération de SQL à partir de questions en français par fine-tuning QLoRA

| | |
|---|---|
| Statut du document | Version 1.3 — janvier 2027 (deux jeux de test et témoin lexical) |
| Responsable | Arona Ben Cherif DIATTA |
| Documents liés | [TRD](TRD.md) · [README](../README.md) |

> Convention : **Livré** = présent dans le dépôt et couvert par des tests ; **Prévu** = pas encore réalisé.
> Aucune valeur de métrique n'est indiquée tant qu'elle n'a pas été mesurée en exécutant le code du dépôt ; elle est notée « à mesurer ».

## 1. Problème

Dans une entreprise, une grande partie des questions métier (« combien de factures impayées par offre ? ») finit en requête SQL écrite par une équipe data. Deux approches existent pour automatiser cette traduction :

- **interroger un grand modèle généraliste par API** : bonnes performances, mais coût à chaque requête, latence réseau et envoi du schéma (voire des données) à un fournisseur externe ;
- **adapter un petit modèle open source** au domaine : exécutable en local, à coût fixe, mais il faut démontrer qu'il généralise et qu'il est sûr à exécuter.

Les modèles généralistes se trompent aussi sur les **pièges métier** propres à un modèle de données (ici : une facture appartient à un *compte*, pas directement à un *client*). Le projet cherche à mesurer, de façon reproductible, ce qu'un fine-tuning QLoRA apporte par rapport au même modèle non adapté, sur des questions en français formulées autrement qu'à l'entraînement, et à encadrer l'exécution des requêtes générées.

## 2. Utilisateurs et cas d'usage

| Utilisateur | Besoin | Cas d'usage |
|---|---|---|
| Ingénieur IA / LLM | Reproduire et étendre l'expérience | Régénérer les données, relancer l'entraînement, comparer des variantes |
| Évaluateur technique | Juger la rigueur de la démarche | Lire les métriques, rejouer l'évaluation sur CPU, inspecter les erreurs |
| Développeur d'application | Intégrer la traduction NL → SQL | Appeler le modèle derrière des garde-fous (lecture seule) |
| Utilisateur métier (cible finale, hors démonstration) | Obtenir un chiffre sans écrire de SQL | Poser une question en français, recevoir le résultat et la requête |

## 3. Objectifs

1. **Mesurer** l'apport du fine-tuning QLoRA par rapport au modèle de base, sur le même jeu de test, avec plusieurs métriques complémentaires.
2. **Garantir la généralisation évaluée** : le test ne contient que des formulations jamais vues à l'entraînement.
3. **Sécuriser l'exécution** : aucune requête générée ne doit pouvoir modifier la base ou sortir du périmètre lecture.
4. **Rendre tout reproductible** : données déterministes, évaluation rejouable sur CPU, entraînement documenté.
5. **Documenter le modèle** (model card) avec ses limites, une fois l'entraînement mesuré.

### Non-objectifs

- Battre l'état de l'art sur des benchmarks publics (Spider, BIRD).
- Couvrir plusieurs dialectes SQL ou plusieurs bases réelles.
- Fournir une interface utilisateur finale ou un service en production.

## 4. Périmètre

### Dans le périmètre

- Base SQLite **fictive** d'un SI commercial générique (clients, comptes, factures, paiements, boutiques), générée de façon déterministe.
- Jeu de données question (français) → SQL généré à partir de gabarits, avec séparation train / test par formulation.
- Fine-tuning QLoRA d'un petit modèle de code open source (notebook GPU).
- Harnais d'évaluation exécutable sur CPU.
- Garde-fous d'exécution SQL.
- Petite API d'inférence (prévue).

### Hors périmètre

- Données réelles ou schémas d'entreprise existants : toutes les données sont simulées.
- Écriture en base (INSERT, UPDATE, DELETE, DDL) : refusée par conception.
- Gestion des droits par utilisateur, authentification, multi-tenant.
- Dialogue multi-tours (questions de suivi, clarification).

## 5. Exigences (MoSCoW)

| ID | Exigence | Priorité | Statut |
|---|---|---|---|
| E1 | Base SQLite fictive déterministe (même graine = mêmes données) | Must | Livré |
| E2 | Jeu train / test généré par gabarits ; formulations de test absentes du train | Must | Livré |
| E3 | Chaque requête de référence s'exécute et renvoie un résultat non vide | Must | Livré |
| E4 | Exactitude d'exécution (comparaison des résultats, pas du texte) | Must | Livré |
| E5 | Exact match après normalisation (casse hors littéraux, espaces, `;` final) | Must | Livré |
| E6 | Taux de SQL valide (garde-fous + compilation sur le schéma) | Must | Livré |
| E7 | Garde-fous : une seule instruction, SELECT/WITH uniquement, mots-clés et fonctions interdits, compilation, autorisateur lecture seule, base en `mode=ro`, délai maximal | Must | Livré |
| E8 | Harnais exécutable sur CPU, en ligne de commande, sur un fichier de prédictions | Must | Livré |
| E9 | Comparaison modèle de base vs modèle adapté (tableau global et par gabarit) | Must | Livré (outil) · résultats à mesurer |
| E10 | Entraînement QLoRA documenté et exécutable sur GPU grand public (T4) | Must | Livré (notebook) · non exécuté à ce jour |
| E11 | Tests automatisés en intégration continue | Must | Livré |
| E12 | Catégorisation des erreurs (vide, refusée, syntaxe/schéma, exécution, résultat différent) | Should | Livré |
| E13 | Model card : données, entraînement, métriques mesurées, limites, usages déconseillés | Should | Prévu (après mesure) |
| E14 | API d'inférence FastAPI : question → SQL validé → résultat plafonné | Should | Prévu |
| E15 | Script de génération des prédictions hors notebook (modèle de base / adaptateur) | Should | Prévu |
| E16 | Jeu de test « difficile » : 12 questions hors gabarits, rédigées séparément | Could | Livré |
| E17 | Intervalles de confiance à 95 % (bootstrap par question et par gabarit) sur les métriques et sur l'écart modèle de base / modèle adapté | Could | Livré |
| E18 | Publication de l'adaptateur LoRA sur un hub de modèles | Could | Prévu |
| E19 | Support d'autres moteurs SQL (PostgreSQL) | Won't (cette version) | — |
| E20 | Écriture en base | Won't | — |

## 6. Critères d'acceptation

| Exigence | Critère vérifiable |
|---|---|
| E1, E2, E3 | `python scripts/preparer_donnees.py` réussit ; `pytest` vérifie le déterminisme et l'absence des formulations de test dans le train |
| E4 – E6 | Sur les requêtes de référence, les trois métriques valent 100 % (`python scripts/evaluer.py --reference`) ; une requête reformulée mais équivalente est juste en exécution et fausse en exact match |
| E7 | Les tests refusent : écritures, DDL, PRAGMA, ATTACH, instructions multiples, fonctions à effet de bord ; acceptent les mots interdits placés dans un littéral ou un commentaire ; interrompent une requête récursive infinie |
| E8 | Le harnais tourne sans GPU ni dépendance hors bibliothèque standard Python (pytest pour les tests) |
| E9 | `python scripts/comparer.py base=… qlora=…` produit un tableau Markdown global et par gabarit |
| E10 | Le notebook enregistre `resultats/resultats.json` (avec le GPU et les versions des bibliothèques) et un rapport par modèle et par jeu. Les scores de Qwen et QLoRA restent à mesurer |
| E11 | Le workflow GitHub Actions exécute la préparation des données et `pytest` à chaque push |
| E13 | La model card ne contient que des valeurs issues de `resultats/` |
| E14 | Une requête d'écriture soumise à l'API est refusée avec un code d'erreur explicite ; le nombre de lignes renvoyées est plafonné |
| E16 | Les 12 questions et leurs SQL normalisés sont absents du train et du test généré. Les références s’exécutent sur deux bases fictives. Le notebook exporte les résultats des deux jeux séparément (`tests/test_lab.py`). |
| E17 | Chaque rapport contient `ic95` pour les trois métriques ; sur les requêtes de référence, chaque intervalle vaut [100 ; 100] ; le calcul est reproductible (graine fixe) ; `comparer.py` affiche l'écart d'exactitude apparié et son intervalle ; un écart nul donne [0 ; 0] et un gain net un intervalle strictement positif ; chaque rapport contient aussi `ic95_gabarit` (gabarits rééchantillonnés), égal au bootstrap simple quand chaque question forme son propre groupe et plus large quand les questions d'un même gabarit réussissent ou échouent ensemble ; `comparer.py` affiche aussi l'écart avec l'intervalle par gabarit (`tests/test_evaluation.py`) |

## 7. Métriques

Toutes sont calculées sur le jeu de test (formulations jamais vues), pour le modèle de base et pour le modèle adapté, avec les mêmes paramètres de génération.

| Métrique | Définition | Valeur base | Valeur QLoRA |
|---|---|---|---|
| Exactitude d'exécution (métrique principale) | % de questions dont la requête prédite renvoie les mêmes lignes que la référence (ordre pris en compte seulement si la référence contient ORDER BY ; flottants arrondis à 2 décimales) | à mesurer | à mesurer |
| Exact match | % de requêtes textuellement identiques à la référence après normalisation | à mesurer | à mesurer |
| SQL valide | % de requêtes qui passent les garde-fous et compilent sur le schéma | à mesurer | à mesurer |
| Requêtes en erreur | Nombre de requêtes vides, refusées, invalides ou en échec d'exécution | à mesurer | à mesurer |
| Exactitude par gabarit | Exactitude d'exécution ventilée par type de question | à mesurer | à mesurer |
| Latence | Secondes par question en génération (GPU indiqué) | à mesurer | à mesurer |
| Intervalle de confiance à 95 % | Pour chaque métrique en % : bootstrap percentile sur les questions de test (1 000 tirages avec remise, graine 0, bornes à 2,5 % et 97,5 %) | à mesurer | à mesurer |
| Intervalle de confiance à 95 % par gabarit | Même calcul, mais en tirant avec remise les 28 gabarits entiers (bootstrap par grappes) : plus prudent, car les questions d'un même gabarit sont corrélées | à mesurer | à mesurer |
| Écart d'exactitude (QLoRA − base) | En points de %, calculé question par question, avec intervalle de confiance à 95 % par bootstrap apparié, par question et par gabarit ; un intervalle qui exclut 0 indique un gain qui dépasse le hasard de l'échantillon de questions | — | à mesurer |

Contrôle d'intégrité du harnais (pas un résultat de modèle) : les requêtes de référence obtiennent 100 % sur les trois métriques (intervalles [100 ; 100]), ce qui est vérifié par les tests.

## 8. Roadmap

| Jalon | Contenu | Statut |
|---|---|---|
| J0 — Socle | Base fictive, jeu de données par gabarits, exactitude d'exécution, notebook QLoRA, CI | Livré |
| J1 — Évaluation rigoureuse et garde-fous | Module `garde_fous`, exact match, taux de SQL valide, catégories d'erreurs, comparaison, CLI, tests | Livré |
| J2 — Mesure | Exécution du notebook sur GPU, publication des rapports dans `resultats/`, mise à jour du README | Prévu |
| J3 — Model card | `MODEL_CARD.md` fondée uniquement sur les résultats mesurés | Prévu |
| J4 — Inférence | Script de prédiction hors notebook, API FastAPI derrière les garde-fous, tests de l'API | Prévu |
| J5 — Robustesse | Intervalles de confiance (bootstrap par question et par gabarit) sur les métriques et l'écart apparié : livré · 12 cas hors gabarits livrés · analyse des erreurs de Qwen après exécution GPU | En cours |

## 9. Risques produit

| Risque | Effet | Atténuation |
|---|---|---|
| Jeu de test trop proche du train (mêmes gabarits) | Scores optimistes | Formulations de test réservées ; 12 cas hors gabarits évalués à part (J5) |
| Métrique unique trompeuse | Conclusions fausses | Trois métriques complémentaires et ventilation par gabarit |
| Écart base / QLoRA dû au hasard (138 questions de test) | Gain surestimé ou annoncé à tort | Intervalles de confiance à 95 % et écart apparié question par question ; intervalles par gabarit, plus prudents, pour les questions corrélées |
| Requête générée dangereuse | Altération ou fuite de données | Garde-fous en couches, base en lecture seule, plafonds |
| Chiffres annoncés sans mesure | Perte de crédibilité | Règle « à mesurer » ; rapports reproductibles et distinction entre témoin lexical et modèles génératifs |

![NL2SQL-FR • French questions to SQL with QLoRA • Customers, accounts, invoices and payments](nl2sql.svg)

[Français](../README.md) · [Open in Colab](https://colab.research.google.com/github/rooniweb/nl2sql-fr-qlora/blob/eca9d254f6256c4546417536e4bbcd4a3436d897/notebooks/finetune_qlora.ipynb) · [Training notebook](../notebooks/finetune_qlora.ipynb) · [MIT license](../LICENSE)

# Can fine-tuning teach a model to calculate the right balance?

A fictional telecom operator wants to know how much customers in Dakar still owe after partial payments. The closest training question asks about mobile accounts alone. Reusing its SQL returns **6,125,220 FCFA**. The correct balance across all offers is **17,203,491 FCFA** after subtracting **608,362 FCFA** in payments from **17,811,853 FCFA** in unpaid invoices.

[Inspect the reference SQL](../README.md) or run the example locally with Python 3.12. The demo uses the standard library and a temporary SQLite database.

```bash
git clone https://github.com/rooniweb/nl2sql-fr-qlora.git
cd nl2sql-fr-qlora
git checkout --detach eca9d254f6256c4546417536e4bbcd4a3436d897
python scripts/demo.py --cas hg-01 --sortie sorties/demo
```

## What the CPU baseline measures

The [retriever](../nl2sql/lexical.py) fits character trigram TF-IDF on 1,272 French training questions. It copies the SQL of the nearest training question by cosine similarity. It has no access to test labels during retrieval.

| Evaluation set | Reference SQL seen in training | Valid SQL | Correct results |
|---|---:|---:|---:|
| [Held-out wording](../data/test.jsonl) | 136/138 | 100% | **95/138 (68.8%)** |
| [New business cases](../data/hors_gabarits.jsonl) | 0/12 | 100% | **0/12 (0%)** |

The first set holds out one phrasing per template. Its 95% cluster bootstrap interval for execution accuracy is 52.2–84.9% across 28 templates. The second set combines familiar concepts in new ways. Inspect these 12 cases individually. Both sets use the same synthetic schema.

## QLoRA experiment

**GPU results are pending.** The notebook evaluates Qwen2.5-Coder-1.5B-Instruct before and after two epochs of completion-only supervised fine-tuning with 4-bit NF4 weights and rank-16 LoRA adapters. It reports execution accuracy, normalized exact match and SQL validity separately for each set, with paired bootstrap intervals for the change in execution accuracy.

Run all cells in a fresh GPU session. The ZIP export contains a summary, four reports and four prediction files. Save `sorties/adaptateur_lora/` separately to reuse the adapter.

```bash
python -m pip install -r requirements.txt
python scripts/preparer_donnees.py
python -m pytest -q
python scripts/evaluer.py --reference --test data/hors_gabarits.jsonl
```

The last command checks the evaluator against its own references. SQL runs through [read-only checks](../nl2sql/garde_fous.py). Matching results on one database cannot establish logical equivalence.

[Architecture](schema-architecture.svg) · [Evaluation protocol in French](TRD.md) · [Roadmap](PRD.md)

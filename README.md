# WebIsoDetect

Reproduction d'anomalies d'isolation sur PostgreSQL 16 (Write Skew, Non-Repeatable Read), détection automatique par graphe de dépendances (Adya `ww`/`wr`/`rw`) et évaluation expérimentale des corrections (**Q1, Q2, Q3**).

## Structure du dépôt

```text
webisodetect/
├── sql/
│   ├── analyseur_atelier2.sql   # Référence SQL Atelier 2 (M3)
│   └── 01_compteur.sql          # Correction (2) : table compteur + CHECK (nb_de_garde >= 1) (M5)
├── collector/
│   ├── trace.py                 # Collecteur d'historiques JSONL avec xmin (M3)
│   └── demo_write_skew.py       # Démo Write Skew RR / SERIALIZABLE (M3)
├── adapters/
│   ├── ops_table.py             # Export mode A des 12 ordonnancements de la table ops (M3)
│   └── history.py               # Normalisation xid -> transaction pour l'analyseur (M3)
├── analyzer/                    # Graphe de précédence, cycles, classification, rapport (M4)
├── app/                         # Prototype FastAPI /medecins/{nom}/quitter (M2)
├── experiments/
│   ├── fixes.py                 # Variantes de base + 3 corrections du Write Skew (M5)
│   └── bench.py                 # Benchmark comparatif Q3 : CSV et graphiques PNG (M5)
├── tests/                       # Tests pytest sur les 12 ordonnancements + mode B (M4)
├── docs/                        # Format commun, étude des logs, notes de lecture, plan du rapport
├── results/                     # Historiques JSONL, logs bruts, résultats du benchmark (CSV/PNG)
├── docker-compose.override.yml  # Activation optionnelle de log_statement=all
├── requirements.txt
└── run_all.py                   # Relance complète de bout en bout (M5)
```

## Prérequis et installation

1. **Démarrer PostgreSQL 16** depuis le dossier du professeur `tp-concurrence/` (non modifié) :

```powershell
cd ..\tp-concurrence
docker compose up -d
```

Vérifier que la base `concurrence` sur le port `5434` contient bien la référence (`12` ordonnancements, `93` opérations dans `ops`) :

```powershell
docker exec tp_conc_pg psql -U etudiant -d concurrence -c "SELECT count(*), count(DISTINCT sched) FROM ops;"
```

*(Pour repartir d'un volume neuf si nécessaire : `docker compose down -v`, puis `docker compose up -d`.)*

2. **Installer les dépendances Python** dans `webisodetect/` :

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Exécution de bout en bout

```powershell
python run_all.py
```

Le script `run_all.py` :
- vérifie PostgreSQL 16 et la table `ops` (`12` ordonnancements / `93` opérations),
- initialise `recherche.gardes` (via `sql/00_recherche.sql` si présent, sinon schéma par défaut),
- exporte les 12 ordonnancements en mode A (`results/histories/ops/`),
- produit les historiques réels RR et SERIALIZABLE (`results/histories/`),
- lance `pytest` si `tests/test_*.py` est présent,
- exécute les tests de fumée des 3 corrections puis `python -m experiments.bench` (`results/bench/summary.csv`, `raw_runs.csv`, `latency_throughput.png`, `outcomes.png`).

## Commandes individuelles utiles

```powershell
# Vérifier les 5 variantes (2 baselines + 3 corrections)
python -m experiments.fixes

# Lancer uniquement le benchmark Q3 (10 paires d'échauffement, 60 paires mesurées)
python -m experiments.bench --warmup 10 --pairs 60

# Générer un historique avec le collecteur (M3)
python -m collector.demo_write_skew --isolation "REPEATABLE READ"
python -m collector.demo_write_skew --isolation SERIALIZABLE
```

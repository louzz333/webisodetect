# WebIsoDetect

Reproduction d'anomalies d'isolation sur PostgreSQL 16 (Write Skew, Non-Repeatable Read), détection automatique par graphe de dépendances (Adya `ww`/`wr`/`rw`) et évaluation expérimentale des corrections (**Q1, Q2, Q3**).

## Structure du dépôt

```text
webisodetect/
├── sql/
│   ├── 00_recherche.sql         # Initialisation schéma recherche et table gardes (M1)
│   ├── reset_recherche.sql      # Remise à zéro atomique de recherche.gardes (M1)
│   ├── 01_compteur.sql          # Correction (2) : table compteur + CHECK (nb_de_garde >= 1) (M5)
│   └── analyseur_atelier2.sql   # Référence SQL Atelier 2 (M3)
├── collector/
│   ├── trace.py                 # Collecteur d'historiques JSONL avec xmin (M3)
│   └── demo_write_skew.py       # Démo Write Skew RR / SERIALIZABLE (M3)
├── adapters/
│   ├── ops_table.py             # Export mode A des 12 ordonnancements de la table ops (M3)
│   └── history.py               # Normalisation xid -> transaction pour l'analyseur (M3)
├── analyzer/
│   ├── graph.py                 # Graphe de dépendances WW/WR/RW modes A et B (M4)
│   ├── cycles.py                # Détection de cycles NetworkX (M4)
│   ├── classify.py              # Classification par forme du cycle uniquement (M4)
│   └── report.py                # Rapport texte et visualisation graphe (M4)
├── app/
│   └── main.py                  # Prototype FastAPI /medecins/{nom}/quitter & quitter_corrige (M2)
├── experiments/
│   ├── run_scenario.py          # Runner des scénarios A, B, C, D (M1)
│   ├── validate_campaign.py     # Validation des campagnes M1 (M1)
│   ├── analyze_campaign.py      # Synthèse statistique et graphiques M1 (M1)
│   ├── test_http.py             # Test HTTP concurrent avec barrière (M2)
│   ├── fixes.py                 # Variantes de base + 3 corrections du Write Skew (M5)
│   └── bench.py                 # Benchmark comparatif Q3 : CSV et graphiques PNG (M5)
├── tests/                       # 44 tests pytest (M1 + M4)
├── docs/                        # Format commun, étude logs, notes M1/M2/M5, plan du rapport
├── results/                     # Historiques JSONL, logs, campagnes M1, benchmark Q3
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
- initialise/réinitialise `recherche.gardes` (`sql/00_recherche.sql`, `sql/reset_recherche.sql`),
- exporte les 12 ordonnancements en mode A (`results/histories/ops/`),
- produit les historiques réels RR et SERIALIZABLE (`collector.demo_write_skew`),
- exécute l'analyse mode B (`M3 -> M4`) et les 44 tests `pytest` (`M1 + M4`),
- lance la campagne concurrente `experiments.run_scenario` (M1),
- teste l'endpoint HTTP corrigé `POST /medecins/{nom}/quitter_corrige` (`experiments.test_http`, M2),
- vérifie les 3 corrections (`experiments.fixes`) puis lance `experiments.bench` (`results/bench/summary.csv`, `raw_runs.csv`, `latency_throughput.png`, `outcomes.png`).

## Commandes individuelles utiles

```powershell
# Tests unitaires et d'intégration (M1 + M4)
python -m pytest -v

# Campagne M1 (scénarios A, B, C, D)
python -m experiments.run_scenario

# Prototype HTTP FastAPI (M2 — démarre uvicorn automatiquement si besoin)
python -m experiments.test_http --isolation "REPEATABLE READ"
python -m experiments.test_http --isolation SERIALIZABLE
python -m experiments.test_http --corrige --repetitions 5

# Vérifier les 3 corrections et lancer le benchmark Q3 (M5)
python -m experiments.fixes
python -m experiments.bench --warmup 10 --pairs 60
```

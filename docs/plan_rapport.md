# Plan détaillé du rapport WebIsoDetect

## Introduction et questions de recherche
- Contexte : anomalies d'isolation concurrentes dans les applications web (exemple des médecins de garde).
- Formulation des trois questions :
  - **Q1 :** Détection automatique par graphe de dépendances (`ww`, `wr`, `rw`) et recherche de cycles.
  - **Q2 :** Anomalies observées en pratique sous `READ COMMITTED`, `REPEATABLE READ` et `SERIALIZABLE`.
  - **Q3 :** Corrections minimales du Write Skew et coût mesuré (débit, latence médiane/p95, abandons `40001`/`23514`).

## 1. Fondements théoriques et état de l'art (`docs/notes_lecture.md`)
- Niveaux d'isolation PostgreSQL vs norme ANSI SQL (Berenson et al., 1995).
- Graphe de dépendances d'Adya (2000) : `ww`, `wr`, `rw` et cycles d'anti-dépendances.
- Vulnérabilités web concrètes : ACIDRain (Warszawski & Bailis, 2017).
- Inférence expérimentale d'anomalies : Elle (Kingsbury & Alvaro, 2020).

## 2. Collecte d'historiques et limites des logs PostgreSQL (Q1 — M3)
- Limites prouvées de `log_statement = all` (`docs/etude_logs.md`, `results/logs/`).
- Contrat commun JSONL (`docs/format_historique.md`) : rôle de `seq`, `xmin` et lectures par prédicat.
- Pont avec la table `ops` du professeur (`adapters/ops_table.py`, `adapters/history.py`).

## 3. Détection automatique par graphe de dépendances (Q1 — M4)
- Construction du graphe en mode A (12 ordonnancements de l'annexe A) et mode B (`xmin`).
- Détection de cycles (NetworkX) et classification par forme de cycle (sans étiquette préalable).
- Validation de bout en bout sur `WS-RR-demo.jsonl` (cycle `rw` détecté) et `WS-S-demo.jsonl` (absence de cycle).

## 4. Reproduction expérimentale et prototype applicatif (Q2 — M1, M2)
- Expériences manuelles et automatisées A (RR), B (SERIALIZABLE), C (RC), D (lecture non répétable).
- Prototype FastAPI (`/medecins/{nom}/quitter` et `/medecins/{nom}/quitter_corrige`) : reproduction HTTP du Write Skew (prototype contrôlé avec `think_time_ms = 500 ms`, `docs/m2_notes.md`) et endpoint corrigé (`SERIALIZABLE` + réessai `40001`).

## 5. Corrections et évaluation de performance (Q3 — M5)
- Présentation des 3 corrections (`experiments/fixes.py`, `sql/01_compteur.sql`) :
  1. `SELECT ... FOR UPDATE` ciblé
  2. Table compteur + `CHECK (nb_de_garde >= 1)` + trigger
  3. `SERIALIZABLE` avec réessai (`SQLSTATE 40001`)
- Protocole expérimental (`experiments/bench.py`) : charge identique, échauffement, métriques.
- Résultats expérimentaux issus de `results/bench/summary.csv` et graphiques (`latency_throughput.png`, `outcomes.png`).
- Discussion : choix de la correction minimale selon le contexte (applicatif vs schéma vs généralité).

## Conclusion et reproductibilité
- Synthèse des réponses à Q1, Q2 et Q3.
- Procédure de relance complète via `python run_all.py` depuis une base vide (`README.md`).

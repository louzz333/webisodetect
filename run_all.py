"""
run_all.py — Script d'intégration bout en bout WebIsoDetect (Membre 5).

Relance l'ensemble de la chaîne reproductible depuis une base PostgreSQL 16 :
1. Vérification de la connexion PostgreSQL et des 12 ordonnancements (table ops).
2. Exécution des scripts SQL présents (00_recherche.sql / reset_recherche.sql ou création par défaut).
3. Export des 12 ordonnancements (mode A) via adapters/ops_table.py.
4. Production des historiques réels (mode B) via collector/demo_write_skew.py (RR et SERIALIZABLE).
5. Analyse automatique et tests pytest (si analyzer/ et tests/ de M4 sont présents).
6. Smoke test des 3 corrections + benchmark comparatif Q3 (experiments/bench.py).

Usage :
    python run_all.py
    python run_all.py --pairs 30 --warmup 5
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import psycopg

from experiments.fixes import DEFAULT_DSN, ensure_gardes_schema

ROOT = Path(__file__).resolve().parent


def run_step(title: str, cmd: list[str], env: dict[str, str] | None = None) -> None:
    print(f"\n=== {title} ===")
    print("> " + " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, env=env, check=True)


def check_database(dsn: str) -> None:
    print("=== 1. Vérification PostgreSQL et table ops ===")
    with psycopg.connect(dsn, autocommit=True) as conn:
        ver = conn.execute("SELECT version()").fetchone()[0]
        ops_count = conn.execute("SELECT count(*) FROM ops").fetchone()[0]
        sched_count = conn.execute("SELECT count(DISTINCT sched) FROM ops").fetchone()[0]
        print(f"PostgreSQL : {ver.split(',')[0]}")
        print(f"Table ops  : {sched_count} ordonnancements, {ops_count} opérations")

        sql_init = ROOT / "sql" / "00_recherche.sql"
        sql_reset = ROOT / "sql" / "reset_recherche.sql"
        if sql_init.exists():
            print(f"Exécution de {sql_init.relative_to(ROOT)}")
            conn.execute(sql_init.read_text(encoding="utf-8"))
        else:
            print("sql/00_recherche.sql absent (M1) -> initialisation par défaut de recherche.gardes")
            ensure_gardes_schema(dsn)

        if sql_reset.exists():
            print(f"Exécution de {sql_reset.relative_to(ROOT)}")
            conn.execute(sql_reset.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Exécution complète WebIsoDetect")
    parser.add_argument("--dsn", default=DEFAULT_DSN)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--pairs", type=int, default=60)
    parser.add_argument("--think-ms", type=float, default=0.0)
    parser.add_argument("--m1-repetitions", type=int, default=None)
    parser.add_argument("--skip-http", action="store_true")
    args = parser.parse_args()

    py = sys.executable
    step_env = {**os.environ, "WEBISODETECT_DSN": args.dsn}
    check_database(args.dsn)

    # 2. Export mode A (table ops)
    if (ROOT / "adapters" / "ops_table.py").exists():
        run_step(
            "2. Export des 12 ordonnancements (mode A)",
            [py, "-m", "adapters.ops_table", "--dsn", args.dsn],
        )

    # 3. Historiques réels (mode B - collecteur M3)
    if (ROOT / "collector" / "demo_write_skew.py").exists():
        run_step(
            "3a. Collecteur Write Skew REPEATABLE READ",
            [py, "-m", "collector.demo_write_skew", "--dsn", args.dsn, "--isolation", "REPEATABLE READ"],
        )
        run_step(
            "3b. Collecteur Write Skew SERIALIZABLE",
            [py, "-m", "collector.demo_write_skew", "--dsn", args.dsn, "--isolation", "SERIALIZABLE"],
        )

    # 4. Analyse M4 (mode B sur historiques M3) et tests unitaires pytest
    if (ROOT / "analyzer" / "report.py").exists() and (ROOT / "adapters" / "history.py").exists():
        run_step(
            "4a. Analyse mode B sur historiques réels (M3 -> M4)",
            [
                py,
                "-c",
                (
                    "from adapters.history import charger; "
                    "from analyzer.graph import from_rows; "
                    "from analyzer.report import analyze, format_report; "
                    "[print(f'--- {p} ---\\n' + format_report(analyze(from_rows(charger(p)[0]), mode='B'))) "
                    "for p in ('results/histories/WS-RR-demo.jsonl', 'results/histories/WS-S-demo.jsonl')]"
                ),
            ],
        )

    test_files = list((ROOT / "tests").glob("test_*.py"))
    if test_files:
        run_step("4b. Suite de tests pytest (M4)", [py, "-m", "pytest", "-v"])
    else:
        print("\n=== 4. Suite de tests pytest ===")
        print("Aucun test_* trouvé dans tests/ pour le moment (en attente de M4).")

    # 5. Expériences M1 (si présentes)
    if (ROOT / "experiments" / "run_scenario.py").exists():
        m1_cmd = [py, "-m", "experiments.run_scenario", "--dsn", args.dsn]
        if args.m1_repetitions is not None:
            m1_cmd.extend(["--repetitions", str(args.m1_repetitions)])
        run_step("5. Scénarios concurrents M1", m1_cmd, env=step_env)

    # 5b. Prototype HTTP FastAPI M2 (si présent)
    if not args.skip_http and (ROOT / "experiments" / "test_http.py").exists():
        run_step(
            "5b. Prototype HTTP FastAPI M2 (endpoint corrigé)",
            [
                py,
                "-m",
                "experiments.test_http",
                "--corrige",
                "--repetitions",
                "1",
                "--run-id",
                "WS-HTTP-CORR-01",
            ],
            env=step_env,
        )

    # 6. Vérification des 3 corrections + benchmark Q3 (M5)
    run_step("6a. Vérification des 3 corrections (M5)", [py, "-m", "experiments.fixes", "--dsn", args.dsn])
    run_step(
        "6b. Benchmark comparatif Q3 (M5)",
        [
            py,
            "-m",
            "experiments.bench",
            "--dsn",
            args.dsn,
            "--warmup",
            str(args.warmup),
            "--pairs",
            str(args.pairs),
            "--think-ms",
            str(args.think_ms),
        ],
    )

    print("\n=== Exécution bout-en-bout terminée avec succès ===")


if __name__ == "__main__":
    main()

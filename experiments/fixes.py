"""
experiments/fixes.py — Implémentation des 3 corrections du Write Skew (Membre 5, Q3).

Variantes supportées :
- baseline_rc            : READ COMMITTED sans protection (reproduit le write skew)
- baseline_rr            : REPEATABLE READ sans protection (reproduit le write skew)
- fix_for_update         : READ COMMITTED + SELECT ... FOR UPDATE ciblé (ORDER BY nom)
- fix_constraint         : READ COMMITTED + table compteur avec CHECK (nb_de_garde >= 1)
- fix_serializable_retry : SERIALIZABLE + réessai sur SQLSTATE 40001
"""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import psycopg

DEFAULT_DSN = "postgresql://etudiant:ensam2026@localhost:5434/concurrence"
COMPTEUR_SQL_PATH = Path(__file__).resolve().parent.parent / "sql" / "01_compteur.sql"


@dataclass(frozen=True)
class VariantSpec:
    """Configuration d'une variante expérimentale."""

    name: str
    isolation: str
    use_for_update: bool = False
    use_counter_trigger: bool = False
    max_retries: int = 0


VARIANTS: dict[str, VariantSpec] = {
    "baseline_rc": VariantSpec(
        name="baseline_rc",
        isolation="READ COMMITTED",
    ),
    "baseline_rr": VariantSpec(
        name="baseline_rr",
        isolation="REPEATABLE READ",
    ),
    "fix_for_update": VariantSpec(
        name="fix_for_update",
        isolation="READ COMMITTED",
        use_for_update=True,
    ),
    "fix_constraint": VariantSpec(
        name="fix_constraint",
        isolation="READ COMMITTED",
        use_counter_trigger=True,
    ),
    "fix_serializable_retry": VariantSpec(
        name="fix_serializable_retry",
        isolation="SERIALIZABLE",
        max_retries=6,
    ),
}


@dataclass
class TxOutcome:
    """Résultat mesuré pour une transaction logique."""

    tx: str
    doctor: str
    committed: bool
    departed: bool
    aborted: bool
    retries: int
    errors_40001: int
    sqlstate: str | None
    latency_ms: float


def ensure_gardes_schema(dsn: str = DEFAULT_DSN) -> None:
    """Crée le schéma recherche et la table gardes s'ils n'existent pas encore."""
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS recherche")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS recherche.gardes (
                nom TEXT PRIMARY KEY,
                de_garde BOOLEAN NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO recherche.gardes (nom, de_garde)
            VALUES ('Alami', TRUE), ('Bennani', TRUE)
            ON CONFLICT (nom) DO NOTHING
            """
        )


def configure_counter_constraint(dsn: str = DEFAULT_DSN, enabled: bool = False) -> None:
    """Installe la table compteur si besoin et active/désactive le trigger."""
    ensure_gardes_schema(dsn)
    with psycopg.connect(dsn, autocommit=True) as conn:
        if enabled:
            sql_text = COMPTEUR_SQL_PATH.read_text(encoding="utf-8")
            conn.execute(sql_text)
            conn.execute(
                "ALTER TABLE recherche.gardes ENABLE TRIGGER trg_maj_garde_compteur"
            )
        else:
            has_trigger = conn.execute(
                """
                SELECT 1
                FROM pg_trigger
                WHERE tgname = 'trg_maj_garde_compteur'
                  AND tgrelid = 'recherche.gardes'::regclass
                """
            ).fetchone()
            if has_trigger:
                conn.execute(
                    "ALTER TABLE recherche.gardes DISABLE TRIGGER trg_maj_garde_compteur"
                )


def reset_gardes(dsn: str = DEFAULT_DSN, sync_counter: bool = False) -> None:
    """Remet Alami et Bennani de garde (et resynchronise le compteur si actif)."""
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("UPDATE recherche.gardes SET de_garde = TRUE WHERE nom IN ('Alami', 'Bennani')")
        if sync_counter:
            conn.execute(
                """
                INSERT INTO recherche.garde_compteur (id, nb_de_garde)
                VALUES (1, (SELECT count(*)::integer FROM recherche.gardes WHERE de_garde))
                ON CONFLICT (id) DO UPDATE
                SET nb_de_garde = EXCLUDED.nb_de_garde
                """
            )


def count_on_duty(dsn: str = DEFAULT_DSN) -> int:
    """Retourne le nombre actuel de médecins de garde."""
    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            "SELECT count(*) FROM recherche.gardes WHERE de_garde"
        ).fetchone()
        return int(row[0])


def run_quitter_tx(
    dsn: str,
    tx: str,
    doctor: str,
    spec: VariantSpec,
    barrier: threading.Barrier | None = None,
    think_time_ms: float = 0.0,
) -> TxOutcome:
    """
    Exécute une demande de départ pour `doctor` selon la variante `spec`.

    Note sur la barrière :
    - Sans FOR UPDATE, la barrière est placée après la lecture (sur la tentative 0)
      pour garantir le chevauchement lecture-avant-écriture.
    - Avec FOR UPDATE, la barrière est placée juste avant la lecture verrouillante,
      sinon le premier thread bloquerait sur la barrière pendant que le second
      attend le verrou PostgreSQL (interblocage côté Python).
    """
    t0 = time.perf_counter()
    retries = 0
    errors_40001 = 0
    aborts = 0
    last_sqlstate: str | None = None

    for attempt in range(spec.max_retries + 1):
        try:
            with psycopg.connect(dsn, autocommit=True) as conn:
                conn.execute(f"BEGIN ISOLATION LEVEL {spec.isolation}")
                try:
                    if spec.use_for_update and barrier is not None and attempt == 0:
                        barrier.wait()

                    query = (
                        "SELECT nom FROM recherche.gardes WHERE de_garde = TRUE "
                        "ORDER BY nom FOR UPDATE"
                        if spec.use_for_update
                        else "SELECT nom FROM recherche.gardes WHERE de_garde = TRUE ORDER BY nom"
                    )
                    presents = conn.execute(query).fetchall()

                    if not spec.use_for_update and barrier is not None and attempt == 0:
                        barrier.wait()

                    if think_time_ms > 0:
                        time.sleep(think_time_ms / 1000.0)

                    departed = False
                    if len(presents) >= 2:
                        conn.execute(
                            "UPDATE recherche.gardes SET de_garde = FALSE WHERE nom = %s",
                            [doctor],
                        )
                        departed = True

                    conn.execute("COMMIT")
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    return TxOutcome(
                        tx=tx,
                        doctor=doctor,
                        committed=True,
                        departed=departed,
                        aborted=False,
                        retries=retries,
                        errors_40001=errors_40001,
                        sqlstate=None,
                        latency_ms=latency_ms,
                    )
                except psycopg.Error as exc:
                    last_sqlstate = exc.sqlstate
                    aborts += 1
                    try:
                        conn.execute("ROLLBACK")
                    except psycopg.Error:
                        pass

                    if exc.sqlstate == "40001":
                        errors_40001 += 1
                        if attempt < spec.max_retries:
                            retries += 1
                            backoff = 0.004 * (2**attempt) + random.uniform(0.0, 0.004)
                            time.sleep(backoff)
                            continue

                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    return TxOutcome(
                        tx=tx,
                        doctor=doctor,
                        committed=False,
                        departed=False,
                        aborted=True,
                        retries=retries,
                        errors_40001=errors_40001,
                        sqlstate=last_sqlstate,
                        latency_ms=latency_ms,
                    )
        except threading.BrokenBarrierError:
            break

    latency_ms = (time.perf_counter() - t0) * 1000.0
    return TxOutcome(
        tx=tx,
        doctor=doctor,
        committed=False,
        departed=False,
        aborted=True,
        retries=retries,
        errors_40001=errors_40001,
        sqlstate=last_sqlstate,
        latency_ms=latency_ms,
    )


def run_concurrent_pair(
    variant_name: str,
    dsn: str = DEFAULT_DSN,
    use_barrier: bool = True,
    think_time_ms: float = 0.0,
) -> tuple[list[TxOutcome], int, float]:
    """
    Lance T1 (Alami) et T2 (Bennani) en parallèle sur une base remise à zéro.
    Retourne (outcomes, remaining_doctors, pair_wall_ms).
    """
    spec = VARIANTS[variant_name]
    reset_gardes(dsn, sync_counter=spec.use_counter_trigger)
    barrier = threading.Barrier(2, timeout=5.0) if use_barrier else None
    results: list[TxOutcome | None] = [None, None]

    def worker(idx: int, tx: str, doc: str) -> None:
        results[idx] = run_quitter_tx(
            dsn=dsn,
            tx=tx,
            doctor=doc,
            spec=spec,
            barrier=barrier,
            think_time_ms=think_time_ms,
        )

    t_pair_start = time.perf_counter()
    threads = [
        threading.Thread(target=worker, args=(0, "T1", "Alami")),
        threading.Thread(target=worker, args=(1, "T2", "Bennani")),
    ]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    pair_wall_ms = (time.perf_counter() - t_pair_start) * 1000.0

    outcomes = [r for r in results if r is not None]
    remaining = count_on_duty(dsn)
    return outcomes, remaining, pair_wall_ms


def smoke_test_all(dsn: str = DEFAULT_DSN) -> None:
    """Vérifie manuellement chaque variante sur une paire concurrente."""
    ensure_gardes_schema(dsn)
    for name, spec in VARIANTS.items():
        configure_counter_constraint(dsn, enabled=spec.use_counter_trigger)
        outcomes, remaining, wall_ms = run_concurrent_pair(name, dsn=dsn)
        invariant_ok = remaining >= 1
        summary = ", ".join(
            f"{o.tx}({'commit' if o.committed else 'abort'}:{o.sqlstate or 'ok'}, "
            f"depart={o.departed}, retries={o.retries})"
            for o in outcomes
        )
        print(
            f"[{name:22}] {summary} | restants={remaining} "
            f"| invariant={'OK' if invariant_ok else 'VIOLE'} | {wall_ms:.1f} ms"
        )
    configure_counter_constraint(dsn, enabled=False)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Smoke test des 5 variantes WebIsoDetect")
    parser.add_argument("--dsn", default=DEFAULT_DSN)
    args = parser.parse_args()
    smoke_test_all(dsn=args.dsn)

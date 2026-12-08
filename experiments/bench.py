"""
experiments/bench.py — Benchmark comparatif des variantes et corrections du Write Skew (Membre 5, Q3).

Exécute la même charge (paires concurrentes T1=Alami, T2=Bennani) sur :
- baseline_rc            : READ COMMITTED (non protégé)
- baseline_rr            : REPEATABLE READ (non protégé)
- fix_for_update         : READ COMMITTED + SELECT ... FOR UPDATE
- fix_constraint         : READ COMMITTED + table compteur (CHECK nb_de_garde >= 1)
- fix_serializable_retry : SERIALIZABLE + réessai sur SQLSTATE 40001

Mesure : total, validées, abandons, échecs 40001, violations d'invariant,
débit (tx/s), latence médiane et p95 (ms).
Exporte : results/bench/summary.csv, raw_runs.csv et 2 graphiques PNG.
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from experiments.fixes import (
    DEFAULT_DSN,
    VARIANTS,
    TxOutcome,
    configure_counter_constraint,
    ensure_gardes_schema,
    run_concurrent_pair,
)


def percentile(values: list[float], pct: float) -> float:
    """Calcule un centile (ex. 95) par interpolation linéaire."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (pct / 100.0)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    frac = rank - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac


def benchmark_variant(
    variant_name: str,
    dsn: str,
    warmup_pairs: int,
    measured_pairs: int,
    think_time_ms: float,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Exécute échauffement + répétitions mesurées pour une variante donnée."""
    spec = VARIANTS[variant_name]
    configure_counter_constraint(dsn, enabled=spec.use_counter_trigger)

    for _ in range(warmup_pairs):
        run_concurrent_pair(
            variant_name, dsn=dsn, use_barrier=True, think_time_ms=think_time_ms
        )

    outcomes: list[TxOutcome] = []
    raw_rows: list[dict[str, object]] = []
    total_wall_ms = 0.0
    invariant_violations = 0

    for pair_idx in range(1, measured_pairs + 1):
        pair_outcomes, remaining, pair_wall_ms = run_concurrent_pair(
            variant_name, dsn=dsn, use_barrier=True, think_time_ms=think_time_ms
        )
        total_wall_ms += pair_wall_ms
        invariant_ok = remaining >= 1
        if not invariant_ok:
            invariant_violations += 1

        for o in pair_outcomes:
            outcomes.append(o)
            raw_rows.append(
                {
                    "variant": variant_name,
                    "pair_idx": pair_idx,
                    "tx": o.tx,
                    "doctor": o.doctor,
                    "committed": o.committed,
                    "departed": o.departed,
                    "aborted": o.aborted,
                    "retries": o.retries,
                    "errors_40001": o.errors_40001,
                    "sqlstate": o.sqlstate or "",
                    "latency_ms": round(o.latency_ms, 3),
                    "pair_remaining": remaining,
                    "invariant_ok": invariant_ok,
                }
            )

    total_tx = len(outcomes)
    total_retries = sum(o.retries for o in outcomes)
    committed = sum(1 for o in outcomes if o.committed)
    departed = sum(1 for o in outcomes if o.committed and o.departed)
    refused = sum(1 for o in outcomes if o.committed and not o.departed)
    aborted_final = sum(1 for o in outcomes if o.aborted)
    errors_40001 = sum(o.errors_40001 for o in outcomes)
    aborted_attempts = aborted_final + total_retries
    total_attempts = total_tx + total_retries

    latencies = [o.latency_ms for o in outcomes]
    active_wall_s = total_wall_ms / 1000.0
    throughput_tx_s = (total_tx / active_wall_s) if active_wall_s > 0 else 0.0

    summary = {
        "variant": variant_name,
        "isolation": spec.isolation,
        "warmup_pairs": warmup_pairs,
        "measured_pairs": measured_pairs,
        "total_tx": total_tx,
        "total_attempts": total_attempts,
        "committed": committed,
        "departed": departed,
        "refused": refused,
        "aborted_final": aborted_final,
        "aborted_attempts": aborted_attempts,
        "errors_40001": errors_40001,
        "invariant_violations": invariant_violations,
        "active_wall_s": round(active_wall_s, 4),
        "throughput_tx_s": round(throughput_tx_s, 2),
        "latency_median_ms": round(statistics.median(latencies), 2) if latencies else 0.0,
        "latency_p95_ms": round(percentile(latencies, 95.0), 2) if latencies else 0.0,
    }
    return summary, raw_rows


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    """Écrit une liste de dictionnaires homogènes en CSV UTF-8."""
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def generate_charts(summaries: list[dict[str, object]], out_dir: Path) -> None:
    """Génère les graphiques comparatifs de latence, débit et issues."""
    labels = [str(s["variant"]) for s in summaries]
    short_labels = [
        lbl.replace("baseline_", "base\n").replace("fix_", "fix\n") for lbl in labels
    ]
    med_ms = [float(s["latency_median_ms"]) for s in summaries]
    p95_ms = [float(s["latency_p95_ms"]) for s in summaries]
    throughput = [float(s["throughput_tx_s"]) for s in summaries]
    violations = [int(s["invariant_violations"]) for s in summaries]

    # 1. Latence & Débit
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8))
    x = list(range(len(labels)))
    width = 0.36
    ax1.bar([i - width / 2 for i in x], med_ms, width, label="Médiane (ms)", color="#2b6cb0")
    ax1.bar([i + width / 2 for i in x], p95_ms, width, label="p95 (ms)", color="#ed8936")
    ax1.set_xticks(x)
    ax1.set_xticklabels(short_labels, fontsize=9)
    ax1.set_ylabel("Latence (ms)")
    ax1.set_title("Latence par transaction (médiane et p95)")
    ax1.legend()
    ax1.grid(axis="y", linestyle="--", alpha=0.4)

    bar_colors = ["#c53030" if v > 0 else "#2f855a" for v in violations]
    bars = ax2.bar(x, throughput, color=bar_colors)
    ax2.set_xticks(x)
    ax2.set_xticklabels(short_labels, fontsize=9)
    ax2.set_ylabel("Débit (tx/s)")
    ax2.set_title("Débit effectif (rouge = invariant violé)")
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    for bar, viol in zip(bars, violations):
        tag = f"{viol} viol." if viol > 0 else "0 viol."
        ax2.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            tag,
            ha="center",
            va="bottom",
            fontsize=8,
        )

    fig.tight_layout()
    fig.savefig(out_dir / "latency_throughput.png", dpi=150)
    plt.close(fig)

    # 2. Issues des transactions et erreurs 40001
    committed = [int(s["committed"]) for s in summaries]
    aborted_final = [int(s["aborted_final"]) for s in summaries]
    err_40001 = [int(s["errors_40001"]) for s in summaries]

    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    w = 0.25
    ax.bar([i - w for i in x], committed, w, label="Validées (final)", color="#2f855a")
    ax.bar(x, aborted_final, w, label="Abandons finaux (ex. 23514)", color="#805ad5")
    ax.bar([i + w for i in x], err_40001, w, label="Échecs SQLSTATE 40001", color="#dd6b20")
    ax.set_xticks(x)
    ax.set_xticklabels(short_labels, fontsize=9)
    ax.set_ylabel("Nombre d'événements")
    ax.set_title("Issues des transactions et erreurs 40001 sous charge identique")
    ax.set_ylim(0, max(committed + aborted_final + err_40001, default=1) * 1.22)
    ax.legend(loc="upper center", ncol=3, frameon=True)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    fig.savefig(out_dir / "outcomes.png", dpi=150)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark WebIsoDetect (Membre 5)")
    parser.add_argument("--dsn", default=DEFAULT_DSN)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--pairs", type=int, default=60)
    parser.add_argument("--think-ms", type=float, default=0.0)
    parser.add_argument("--out-dir", default="results/bench")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ensure_gardes_schema(args.dsn)
    summaries: list[dict[str, object]] = []
    all_raw: list[dict[str, object]] = []

    try:
        for variant_name in VARIANTS:
            summary, raw = benchmark_variant(
                variant_name=variant_name,
                dsn=args.dsn,
                warmup_pairs=args.warmup,
                measured_pairs=args.pairs,
                think_time_ms=args.think_ms,
            )
            summaries.append(summary)
            all_raw.extend(raw)
    finally:
        configure_counter_constraint(args.dsn, enabled=False)

    write_csv(out_dir / "summary.csv", summaries)
    write_csv(out_dir / "raw_runs.csv", all_raw)
    generate_charts(summaries, out_dir)

    print(
        f"\n{'Variante':24} {'Total':>5} {'Valid':>5} {'Ab.Fin':>6} "
        f"{'40001':>5} {'Viol':>4} {'Débit(tx/s)':>11} {'Med(ms)':>8} {'p95(ms)':>8}"
    )
    print("-" * 86)
    for s in summaries:
        print(
            f"{s['variant']:24} {s['total_tx']:5} {s['committed']:5} "
            f"{s['aborted_final']:6} {s['errors_40001']:5} {s['invariant_violations']:4} "
            f"{s['throughput_tx_s']:11.2f} {s['latency_median_ms']:8.2f} {s['latency_p95_ms']:8.2f}"
        )
    print(f"\nExporté dans : {out_dir}/summary.csv, raw_runs.csv, latency_throughput.png, outcomes.png")


if __name__ == "__main__":
    main()

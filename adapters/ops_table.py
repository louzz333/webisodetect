"""
adapters/ops_table.py — Pont entre la table `ops` du professeur et le format commun
(Membre 3, WebIsoDetect). Lecture seule : la table ops n'est jamais modifiée.

    python adapters/ops_table.py                 # exporte les 12 ordonnancements
    python adapters/ops_table.py --sched Sa      # un seul
    python adapters/ops_table.py --out results/histories/ops

Chaque ordonnancement devient results/histories/ops/<sched>.jsonl.
Correspondance : sched -> run_id, pos -> seq, tx -> "T<tx>", op -> r/w/c/a,
item -> item (pas de version : un ordonnancement théorique n'a pas de MVCC).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import psycopg

DSN = "postgresql://etudiant:ensam2026@localhost:5434/concurrence"

# Normalisation des codes d'opération, au cas où la table utilise d'autres libellés
OPS = {"r": "r", "read": "r", "w": "w", "write": "w",
       "c": "c", "commit": "c", "a": "a", "abort": "a", "rollback": "a"}


def normaliser(sched, pos, tx, op, item) -> dict:
    op_n = OPS.get(str(op).strip().lower())
    if op_n is None:
        raise ValueError(f"{sched} pos {pos} : opération inconnue {op!r}")
    tx_s = str(tx).strip()
    return {
        "run_id": sched, "seq": int(pos),
        "tx": tx_s if tx_s.upper().startswith("T") else f"T{tx_s}",
        "op": op_n,
        "item": None if op_n in ("c", "a") or item is None else str(item).strip(),
        "version": None, "valeur": None, "nouvelle_valeur": None,
        "isolation": None, "sqlstate": None,
    }


def charger(dsn: str = DSN, sched: str | None = None) -> dict[str, list[dict]]:
    """Renvoie {sched: [opérations au format commun, triées par seq]}."""
    q = "SELECT sched, pos, tx, op, item FROM ops"
    params: list = []
    if sched:
        q += " WHERE sched = %s"
        params.append(sched)
    q += " ORDER BY sched, pos"
    historiques: dict[str, list[dict]] = {}
    with psycopg.connect(dsn) as conn:
        for row in conn.execute(q, params):
            historiques.setdefault(row[0], []).append(normaliser(*row))
    return historiques


def en_texte(hist: list[dict]) -> str:
    """Notation compacte r1(A) w2(A) c1, pour comparer avec afficher('Sa')."""
    return " ".join(f"{e['op']}{e['tx'][1:]}" + (f"({e['item']})" if e["item"] else "")
                    for e in hist)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dsn", default=DSN)
    p.add_argument("--sched")
    p.add_argument("--out", default="results/histories/ops")
    a = p.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    hs = charger(a.dsn, a.sched)
    for nom, hist in hs.items():
        with (out / f"{nom}.jsonl").open("w", encoding="utf-8") as f:
            for e in hist:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        print(f"{nom:16} {len(hist):3} ops  {en_texte(hist)}")
    print(f"{len(hs)} ordonnancement(s), {sum(map(len, hs.values()))} opérations -> {out}/")


if __name__ == "__main__":
    main()

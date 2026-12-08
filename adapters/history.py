"""
adapters/history.py — Charger un historique du collecteur pour l'analyseur (Membre 3).

Le collecteur écrit, pour chaque lecture, la version lue sous la forme "xid:<n>"
(xmin = transaction PostgreSQL qui a créé cette version). L'analyseur (mode B)
raisonne en noms de transactions (T1, T2) ou "initial".

Le mapping xid -> transaction se déduit de l'historique lui-même, sans saisie
à la main : chaque écriture w enregistre comme version le xid de SA transaction
(UPDATE ... RETURNING xmin). Donc :
  - un xid qui apparaît sur une écriture de Tk  -> "Tk"
  - un xid lu mais écrit par aucune transaction de l'exécution -> "initial"
    (version créée avant l'exécution, ex. par la remise à zéro)

    from adapters.history import charger
    rows, xid_map = charger("results/histories/WS-RR.jsonl")
    res = analyze(from_rows(rows), mode="B")   # versions déjà résolues
"""

from __future__ import annotations

import json
from pathlib import Path

INITIAL = "initial"


def construire_xid_map(rows: list[dict]) -> dict[str, str]:
    """{"xid:772": "T2", "xid:773": "T1", "xid:771": "initial", ...}"""
    ecrivains: dict[str, str] = {}
    for r in rows:
        if r["op"] == "w" and r.get("version"):
            autre = ecrivains.setdefault(r["version"], r["tx"])
            if autre != r["tx"]:  # deux transactions avec le même xid : impossible
                raise ValueError(f"xid {r['version']} attribué à {autre} et {r['tx']}")
    xid_map = dict(ecrivains)
    for r in rows:
        v = r.get("version")
        if r["op"] == "r" and v and v not in xid_map:
            xid_map[v] = INITIAL
    return xid_map


def charger(chemin: str | Path) -> tuple[list[dict], dict[str, str]]:
    """Lit un fichier JSON Lines du collecteur. Renvoie (opérations triées par seq, xid_map)."""
    with Path(chemin).open(encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    rows.sort(key=lambda r: r["seq"])
    xid_map = construire_xid_map(rows)
    for r in rows:  # version résolue pour l'analyseur ; le xid brut reste dans "xid"
        if r.get("version"):
            r["xid"] = r["version"]
            r["version"] = xid_map[r["version"]] if r["op"] == "r" else r["tx"]
    return rows, xid_map

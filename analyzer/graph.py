"""Construction du graphe de dépendances (WW, WR, RW) à partir d'un historique.

Convention : arc Ti -> Tj si une opération de Ti précède une opération
conflictuelle de Tj (même item, transactions différentes, >= 1 écriture).
Seules les transactions validées (op 'c') comptent.
"""
import re
from dataclasses import dataclass
from typing import Optional
import networkx as nx

INITIAL = "initial"          # version lue = valeur d'origine (avant toute écriture)


@dataclass(frozen=True)
class Op:
    seq: int
    tx: str                  # "T1"
    op: str                  # r, w, c, a
    item: Optional[str] = None
    version: Optional[str] = None   # mode B : tx qui a écrit la version lue, ou "initial"


# ---------- Entrées -------------------------------------------------------

def parse_schedule(text: str) -> list:
    """'r1(A) w2(A) c1' -> [Op(...)]  (format de l'annexe A)."""
    ops = []
    for i, tok in enumerate(text.split(), start=1):
        m = re.fullmatch(r"([rwca])(\d+)(?:\((\w+)\))?", tok)
        if not m:
            raise ValueError(f"opération illisible : {tok!r}")
        ops.append(Op(i, f"T{m.group(2)}", m.group(1), m.group(3)))
    return ops


def from_rows(rows) -> list:
    """Lignes du format commun (dicts : seq, tx, op, item, version) ou
    tuples (tx, op, item) dans l'ordre de la table `ops` du professeur."""
    ops = []
    for i, r in enumerate(rows, start=1):
        if isinstance(r, dict):
            ops.append(Op(int(r.get("seq", i)), _tx(r["tx"]), r["op"], r.get("item"), r.get("version")))
        else:
            tx, op, item = r
            ops.append(Op(i, _tx(tx), op, item))
    return sorted(ops, key=lambda o: o.seq)


def _tx(name) -> str:
    name = str(name)
    return f"T{name}" if name.isdigit() else name


# ---------- Graphe --------------------------------------------------------

def _add_dep(g, u, v, kind, item):
    if not g.has_edge(u, v):
        g.add_edge(u, v, deps=[], types=set())
    if (kind, item) not in g[u][v]["deps"]:
        g[u][v]["deps"].append((kind, item))
    g[u][v]["types"].add(kind)


def build_graph(ops, mode: str = "A", xid_map: Optional[dict] = None) -> nx.DiGraph:
    """mode 'A' : d'après l'ordre des opérations (ordonnancements classiques).
    mode 'B' : d'après les versions lues (MVCC / instantanés)."""
    ops = sorted(ops, key=lambda o: o.seq)
    committed = {o.tx for o in ops if o.op == "c"}
    g = nx.DiGraph()
    g.add_nodes_from(sorted(committed))
    data = [o for o in ops if o.op in ("r", "w") and o.tx in committed]
    if mode == "A":
        _mode_a(g, data)
    elif mode == "B":
        _mode_b(g, ops, data, committed, xid_map or {})
    else:
        raise ValueError("mode doit valoir 'A' ou 'B'")
    return g


def _mode_a(g, data):
    names = {"rw": "RW", "wr": "WR", "ww": "WW"}
    for i, a in enumerate(data):
        for b in data[i + 1:]:
            if a.item == b.item and a.tx != b.tx and "w" in (a.op, b.op):
                _add_dep(g, a.tx, b.tx, names[a.op + b.op], a.item)


def _mode_b(g, ops, data, committed, xid_map):
    commit_seq = {o.tx: o.seq for o in ops if o.op == "c"}
    # ordre des versions d'un item = ordre de validation des écrivains
    order = {}
    for o in data:
        if o.op == "w":
            order.setdefault(o.item, set()).add(o.tx)
    order = {it: sorted(txs, key=commit_seq.get) for it, txs in order.items()}
    for it, writers in order.items():                     # WW entre versions consécutives
        for u, v in zip(writers, writers[1:]):
            _add_dep(g, u, v, "WW", it)
    for r in data:
        if r.op != "r":
            continue
        if r.version is None:
            raise ValueError(f"mode B : version manquante pour {r}")
        w = None if r.version == INITIAL else xid_map.get(r.version, r.version)
        if w == r.tx:                                     # lit sa propre écriture
            continue
        writers = order.get(r.item, [])
        if w is not None:
            if w not in committed:
                continue
            _add_dep(g, w, r.tx, "WR", r.item)
            nxt = writers[writers.index(w) + 1] if w in writers and writers.index(w) + 1 < len(writers) else None
        else:
            nxt = writers[0] if writers else None
        if nxt is not None and nxt != r.tx:               # anti-dépendance : la version suivante
            _add_dep(g, r.tx, nxt, "RW", r.item)

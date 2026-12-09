"""Proposition d'anomalie d'après la FORME du cycle uniquement (jamais le nom du scénario).
C'est une heuristique, pas une preuve."""


def classify_cycle(g, cycle) -> tuple:
    n = len(cycle)
    edges = [(cycle[i], cycle[(i + 1) % n]) for i in range(n)]
    types = [g[u][v]["types"] for u, v in edges]
    items = {it for u, v in edges for _, it in g[u][v]["deps"]}

    # Lost update : 2 transactions, un seul item, WW + anti-dépendance
    if n == 2 and len(items) == 1 and any("WW" in t for t in types) and any("RW" in t for t in types):
        return "lost update (profil)", "2 transactions, un seul item, écriture écrasée après lecture"
    # Nombre minimal d'arcs RW nécessaires pour fermer le cycle
    min_rw = sum(1 for t in types if t == {"RW"})
    if min_rw == 0:
        return "cycle WW/WR (G1c)", "circulation d'information circulaire, sans anti-dépendance"
    if min_rw == 1:
        return "read skew / non-repeatable read (G-single)", "une seule anti-dépendance dans le cycle"
    if n == 2:
        return "write skew", "2 arcs RW opposés sur des items différents, sans conflit d'écriture"
    return "write skew généralisé (G2)", f"cycle de {n} transactions fait d'anti-dépendances"

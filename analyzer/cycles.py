"""Détection de cycles (NetworkX)."""
import networkx as nx


def find_cycles(g: nx.DiGraph) -> list:
    """Tous les cycles simples, chacun écrit à partir de sa plus petite transaction."""
    out = []
    for c in nx.simple_cycles(g):
        k = c.index(min(c))
        out.append(c[k:] + c[:k])
    return sorted(out)


def is_serializable(g: nx.DiGraph) -> bool:
    return nx.is_directed_acyclic_graph(g)

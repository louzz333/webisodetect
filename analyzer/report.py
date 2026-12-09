"""Rapport lisible + dessin du graphe.   python -m analyzer.report "r1(A) w2(A) r2(B) w1(B) c1 c2" """
import sys
from .graph import parse_schedule, build_graph
from .cycles import find_cycles, is_serializable
from .classify import classify_cycle


def analyze(ops, mode="A", xid_map=None) -> dict:
    g = build_graph(ops, mode, xid_map)
    cycles = find_cycles(g)
    return {"graph": g, "serializable": is_serializable(g), "cycles": cycles,
            "classification": [classify_cycle(g, c) for c in cycles]}


def format_report(res) -> str:
    g = res["graph"]
    lines = [f"Transactions validées : {', '.join(g.nodes) or '(aucune)'}", "Arcs :"]
    for u, v, d in g.edges(data=True):
        lines.append(f"  {u} -> {v} : " + ", ".join(f"{k}({i})" for k, i in d["deps"]))
    if not g.edges:
        lines.append("  (aucun)")
    if res["serializable"]:
        lines.append("Résultat : pas de cycle -> sérialisable par conflits")
    else:
        lines.append("Résultat : cycle -> NON sérialisable")
        for c, (label, why) in zip(res["cycles"], res["classification"]):
            lines.append(f"  cycle {' -> '.join(c + [c[0]])} : {label} ({why})")
    return "\n".join(lines)


def draw_graph(res, path="graph.png"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import networkx as nx
    g = res["graph"]
    pos = nx.circular_layout(g)
    nx.draw_networkx(g, pos, node_color="#dbeafe", node_size=1200, arrows=True, connectionstyle="arc3,rad=0.2")
    labels = {(u, v): "\n".join(f"{k}({i})" for k, i in d["deps"]) for u, v, d in g.edges(data=True)}
    nx.draw_networkx_edge_labels(g, pos, labels, font_size=7)
    plt.axis("off"); plt.savefig(path, dpi=150, bbox_inches="tight"); plt.close()


if __name__ == "__main__":
    print(format_report(analyze(parse_schedule(sys.argv[1]))))

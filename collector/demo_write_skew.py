"""
collector/demo_write_skew.py — Produit l'historique d'un write skew (médecins)
avec le collecteur, sans écrire aucun arc à la main. (Membre 3)

    python -m collector.demo_write_skew                       # REPEATABLE READ
    python -m collector.demo_write_skew --isolation SERIALIZABLE

Prérequis : schéma recherche et table gardes(nom, de_garde) de M1.
Une barrière force les deux transactions à lire avant que l'une écrive.
"""

from __future__ import annotations

import argparse
import threading

import psycopg

from collector.trace import Collector

DSN = "postgresql://etudiant:ensam2026@localhost:5434/concurrence"


def quitter(col, dsn, tx, medecin, isolation, barriere, issues):
    with psycopg.connect(dsn) as conn:
        try:
            with col.transaction(conn, tx=tx, isolation=isolation) as t:
                presents = t.read_where("recherche.gardes", "nom",
                                        "de_garde = %s", [True], colonne="de_garde")
                barriere.wait()  # les deux ont lu avant toute écriture
                if len(presents) >= 2:
                    t.write("recherche.gardes", "nom", medecin, "de_garde", False)
            issues[tx] = "commit"
        except psycopg.Error as e:
            issues[tx] = f"abort ({e.sqlstate})"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dsn", default=DSN)
    p.add_argument("--isolation", default="REPEATABLE READ")
    p.add_argument("--run-id")
    a = p.parse_args()
    run_id = a.run_id or "WS-" + "".join(w[0] for w in a.isolation.split()) + "-demo"

    with psycopg.connect(a.dsn, autocommit=True) as c:  # remise à zéro
        c.execute("UPDATE recherche.gardes SET de_garde = TRUE")

    col, barriere, issues = Collector(run_id), threading.Barrier(2), {}
    th = [threading.Thread(target=quitter, args=(col, a.dsn, tx, m, a.isolation, barriere, issues))
          for tx, m in (("T1", "Alami"), ("T2", "Bennani"))]
    for t in th: t.start()
    for t in th: t.join()

    with psycopg.connect(a.dsn) as c:
        restants = c.execute("SELECT count(*) FROM recherche.gardes WHERE de_garde").fetchone()[0]

    chemin = col.dump(f"results/histories/{run_id}.jsonl")
    for e in sorted(col.events, key=lambda e: e["seq"]):
        print(f"{e['seq']:2} {e['tx']} {e['op']} {e['item'] or '':16} "
              f"{e['version'] or '':10} {e['sqlstate'] or ''}")
    print(f"Issues : {issues} | médecins encore de garde : {restants} "
          f"| invariant {'RESPECTÉ' if restants >= 1 else 'CASSÉ'}")
    print(f"Historique -> {chemin}")


if __name__ == "__main__":
    main()

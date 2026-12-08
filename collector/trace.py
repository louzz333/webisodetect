"""
collector/trace.py — Collecteur d'historique de transactions (Membre 3, WebIsoDetect)

Enveloppe autour d'une connexion psycopg 3 : chaque opération (begin implicite,
lecture, écriture, commit, abort) est exécutée sur PostgreSQL ET enregistrée au
format commun de la section 4 du dossier :

    run_id, seq, tx, op (r/w/c/a), item ("table:clé"), version (xmin lu),
    valeur, nouvelle_valeur, isolation, sqlstate

Utilisation (signature à communiquer à M1 et M2 dès le jour 1) :

    from collector.trace import Collector

    col = Collector(run_id="WS-RR-001")
    with col.transaction(conn, tx="T1", isolation="REPEATABLE READ") as t:
        lignes = t.read_where("recherche.gardes", "nom", "de_garde = %s", [True],
                              colonne="de_garde")
        if len(lignes) >= 2:
            t.write("recherche.gardes", "nom", "Alami", "de_garde", False)
    # commit automatique à la sortie du bloc ; abort (avec sqlstate) si exception
    col.dump("results/histories/WS-RR-001.jsonl")

Choix de conception (à justifier dans docs/format_historique.md) :
- seq est attribué quand l'opération se TERMINE côté serveur (après le retour
  de execute). Pour une écriture bloquée par un verrou, c'est donc l'instant où
  l'écriture a réellement eu lieu.
- Une lecture par prédicat (count ... WHERE) est enregistrée comme une lecture
  par ligne effectivement renvoyée, avec son xmin. Limite connue : les lignes
  qui ne satisfont pas le prédicat (fantômes) ne sont pas tracées.
- version = xmin de la ligne lue = identifiant de la transaction qui a créé
  cette version. Limite : si la transaction a elle-même modifié la ligne, xmin
  est son propre xid ; une ligne gelée (VACUUM FREEZE) affiche un xmin spécial.
"""

from __future__ import annotations

import itertools
import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

NIVEAUX = {"READ COMMITTED", "REPEATABLE READ", "SERIALIZABLE", "READ UNCOMMITTED"}


class Collector:
    """Un Collector = une exécution (run_id). Partageable entre threads."""

    def __init__(self, run_id: str):
        self.run_id = run_id
        self._seq = itertools.count(1)
        self._lock = threading.Lock()
        self.events: list[dict[str, Any]] = []

    # -- enregistrement --------------------------------------------------
    def _record(self, **champs: Any) -> dict[str, Any]:
        with self._lock:  # seq global et ordre de la liste cohérents
            ev = {"run_id": self.run_id, "seq": next(self._seq),
                  "t": time.time(), **champs}
            self.events.append(ev)
        return ev

    # -- API publique ----------------------------------------------------
    @contextmanager
    def transaction(self, conn: psycopg.Connection, tx: str,
                    isolation: str = "READ COMMITTED"):
        """Ouvre une transaction tracée. Commit à la sortie, abort si exception."""
        isolation = isolation.upper()
        if isolation not in NIVEAUX:
            raise ValueError(f"niveau d'isolation inconnu : {isolation}")
        conn.autocommit = True  # on pilote BEGIN/COMMIT nous-mêmes
        conn.execute(f"BEGIN ISOLATION LEVEL {isolation}")
        t = TracedTx(self, conn, tx, isolation)
        try:
            yield t
            if not t.termine:
                t.commit()
        except Exception as e:
            if not t.termine:
                t.abort(getattr(e, "sqlstate", None))
            raise

    def dump(self, chemin: str | Path) -> Path:
        """Écrit l'historique en JSON Lines (une opération par ligne), trié par seq."""
        chemin = Path(chemin)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        with chemin.open("w", encoding="utf-8") as f:
            for ev in sorted(self.events, key=lambda e: e["seq"]):
                f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        return chemin


class TracedTx:
    def __init__(self, col: Collector, conn, tx: str, isolation: str):
        self.col, self.conn, self.tx, self.isolation = col, conn, tx, isolation
        self.termine = False

    def _rec(self, op, item=None, version=None, valeur=None,
             nouvelle_valeur=None, sqlstate=None):
        return self.col._record(tx=self.tx, op=op, item=item, version=version,
                                valeur=valeur, nouvelle_valeur=nouvelle_valeur,
                                isolation=self.isolation, sqlstate=sqlstate)

    @staticmethod
    def _item(table: str, cle: Any) -> str:
        return f"{table.split('.')[-1]}:{cle}"

    # -- lectures --------------------------------------------------------
    def read(self, table: str, col_cle: str, cle: Any, colonne: str):
        """Lecture d'une ligne par sa clé. Renvoie la valeur (None si absente)."""
        q = sql.SQL("SELECT xmin::text, {c} FROM {t} WHERE {k} = %s").format(
            c=sql.Identifier(colonne), t=sql.Identifier(*table.split(".")),
            k=sql.Identifier(col_cle))
        row = self.conn.execute(q, [cle]).fetchone()
        if row is None:
            self._rec("r", self._item(table, cle))  # lecture d'une ligne absente
            return None
        self._rec("r", self._item(table, cle), f"xid:{row[0]}", row[1])
        return row[1]

    def read_where(self, table: str, col_cle: str, where: str,
                   params: list | None = None, colonne: str | None = None):
        """Lecture par prédicat : une opération r par ligne renvoyée.

        `where` est un fragment SQL écrit par NOUS (jamais par l'utilisateur),
        `params` sont passés en paramètres. Renvoie [(cle, valeur), ...]."""
        cible = sql.Identifier(colonne or col_cle)
        q = sql.SQL("SELECT {k}, xmin::text, {c} FROM {t} WHERE " + where
                    + " ORDER BY {k}").format(
            k=sql.Identifier(col_cle), c=cible,
            t=sql.Identifier(*table.split(".")))
        rows = self.conn.execute(q, params or []).fetchall()
        for cle, xmin, val in rows:
            self._rec("r", self._item(table, cle), f"xid:{xmin}", val)
        return [(cle, val) for cle, _, val in rows]

    # -- écriture --------------------------------------------------------
    def write(self, table: str, col_cle: str, cle: Any, colonne: str, valeur: Any):
        """UPDATE d'une colonne d'une ligne. Renvoie le nombre de lignes modifiées."""
        q = sql.SQL("UPDATE {t} SET {c} = %s WHERE {k} = %s RETURNING xmin::text").format(
            t=sql.Identifier(*table.split(".")), c=sql.Identifier(colonne),
            k=sql.Identifier(col_cle))
        try:
            rows = self.conn.execute(q, [valeur, cle]).fetchall()
        except psycopg.Error as e:
            # l'écriture a échoué (ex. 40001) : on ne trace pas de w,
            # l'abort sera tracé par transaction()
            raise e
        version = f"xid:{rows[0][0]}" if rows else None  # = xid de cette tx
        self._rec("w", self._item(table, cle), version, nouvelle_valeur=valeur)
        return len(rows)

    # -- fin de transaction ----------------------------------------------
    def commit(self):
        try:
            self.conn.execute("COMMIT")
        except psycopg.Error as e:
            # En SERIALIZABLE, l'échec peut arriver au COMMIT (40001). La
            # transaction est alors déjà terminée côté serveur : on note
            # l'abort sans envoyer de ROLLBACK (qui produirait un WARNING
            # "there is no transaction in progress" dans les logs).
            self._rec("a", sqlstate=e.sqlstate)
            self.termine = True
            raise
        self._rec("c")
        self.termine = True

    def abort(self, sqlstate: str | None = None):
        try:
            self.conn.execute("ROLLBACK")
        finally:
            self._rec("a", sqlstate=sqlstate)
            self.termine = True

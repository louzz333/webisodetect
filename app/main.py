"""
app/main.py — Prototype d'application web FastAPI (Membre 2, WebIsoDetect).

Expose le scénario des médecins de garde (table recherche.gardes) via HTTP :
- POST /medecins/{nom}/quitter         : transaction tracée avec isolation paramétrable
- POST /medecins/{nom}/quitter_corrige : SERIALIZABLE avec réessai automatique sur 40001
- GET  /etat                           : état courant et vérification de l'invariant
- POST /reset                          : remet Alami et Bennani de garde (TRUE)
- POST /runs/{run_id}/dump             : écrit results/histories/{run_id}.jsonl via Collector

Toutes les opérations transactionnelles passent par collector.trace.Collector.
"""

from __future__ import annotations

import itertools
import os
import random
import re
import threading
import time
from pathlib import Path
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from collector.trace import NIVEAUX, Collector

DEFAULT_DSN = "postgresql://etudiant:ensam2026@localhost:5434/concurrence"
DSN = os.environ.get("WEBISODETECT_DSN", DEFAULT_DSN)
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORIES_DIR = ROOT_DIR / "results" / "histories"
MAX_TENTATIVES_CORRIGE = 3

app = FastAPI(
    title="WebIsoDetect API (M2)",
    description="Prototype contrôlé reproduisant le write skew sur recherche.gardes.",
)

# Un Collector partagé par run_id, protégé par verrou pour les requêtes concurrentes.
_collectors_lock = threading.Lock()
_collectors: dict[str, Collector] = {}
_tx_counters: dict[str, itertools.count] = {}


def _valider_run_id(run_id: str) -> str:
    if not run_id or not re.fullmatch(r"[A-Za-z0-9._-]+", run_id):
        raise HTTPException(
            status_code=400,
            detail="run_id invalide (caractères autorisés : A-Z, a-z, 0-9, ., _, -).",
        )
    return run_id


def _get_collector_and_tx(run_id: str, tx: str | None) -> tuple[Collector, str]:
    _valider_run_id(run_id)
    with _collectors_lock:
        col = _collectors.get(run_id)
        if col is None:
            col = Collector(run_id=run_id)
            _collectors[run_id] = col
            _tx_counters[run_id] = itertools.count(1)
        tx_name = tx or f"T{next(_tx_counters[run_id])}"
    return col, tx_name


def _lire_etat() -> dict[str, Any]:
    with psycopg.connect(DSN) as conn:
        rows = conn.execute(
            "SELECT nom, de_garde FROM recherche.gardes ORDER BY nom"
        ).fetchall()
    gardes = [{"nom": nom, "de_garde": bool(de_garde)} for nom, de_garde in rows]
    nb_de_garde = sum(1 for g in gardes if g["de_garde"])
    return {
        "gardes": gardes,
        "de_garde": nb_de_garde,
        "invariant_respecte": nb_de_garde >= 1,
    }


def _executer_tentative_quitter(
    col: Collector,
    tx_name: str,
    nom: str,
    isolation: str,
    think_time_ms: int,
    ctx: dict[str, Any] | None = None,
) -> tuple[int, bool]:
    """Exécute une transaction tracée de départ et retourne (nombre_vu, parti)."""
    with psycopg.connect(DSN) as conn:
        with col.transaction(conn, tx=tx_name, isolation=isolation) as t:
            presents = t.read_where(
                "recherche.gardes",
                "nom",
                "de_garde = %s",
                [True],
                colonne="de_garde",
            )
            nombre_vu = len(presents)
            if ctx is not None:
                ctx["nombre_vu"] = nombre_vu
            if think_time_ms > 0:
                time.sleep(think_time_ms / 1000.0)
            parti = False
            if nombre_vu >= 2:
                nb_modifies = t.write("recherche.gardes", "nom", nom, "de_garde", False)
                parti = nb_modifies > 0
            return nombre_vu, parti


@app.get("/etat")
def get_etat() -> dict[str, Any]:
    """Retourne l'état courant de recherche.gardes et le statut de l'invariant."""
    try:
        return _lire_etat()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/reset")
def post_reset() -> dict[str, Any]:
    """Remet Alami et Bennani à de_garde = TRUE sans toucher au schéma."""
    try:
        with psycopg.connect(DSN, autocommit=True) as conn:
            conn.execute(
                "UPDATE recherche.gardes SET de_garde = TRUE WHERE nom IN ('Alami', 'Bennani')"
            )
        return _lire_etat()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/medecins/{nom}/quitter")
def quitter_garde(
    nom: str,
    isolation: str = Query(default="REPEATABLE READ"),
    think_time_ms: int = Query(default=0, ge=0),
    run_id: str = Query(default="default"),
    tx: str | None = Query(default=None),
) -> JSONResponse:
    """Tente de faire quitter la garde au médecin {nom} dans une transaction tracée."""
    isolation_norm = isolation.strip().upper()
    if isolation_norm not in NIVEAUX:
        raise HTTPException(
            status_code=400,
            detail=f"Niveau d'isolation invalide : {isolation}.",
        )

    col, tx_name = _get_collector_and_tx(run_id, tx)
    ctx: dict[str, Any] = {"nombre_vu": None}
    try:
        nombre_vu, parti = _executer_tentative_quitter(
            col=col,
            tx_name=tx_name,
            nom=nom,
            isolation=isolation_norm,
            think_time_ms=think_time_ms,
            ctx=ctx,
        )
        return JSONResponse(
            status_code=200,
            content={
                "tx": tx_name,
                "medecin": nom,
                "run_id": run_id,
                "isolation": isolation_norm,
                "issue": "commit",
                "sqlstate": None,
                "nombre_vu": nombre_vu,
                "parti": parti,
                "etat": _lire_etat(),
            },
        )
    except psycopg.Error as exc:
        status_code = 409 if exc.sqlstate == "40001" else 500
        return JSONResponse(
            status_code=status_code,
            content={
                "tx": tx_name,
                "medecin": nom,
                "run_id": run_id,
                "isolation": isolation_norm,
                "issue": "abort",
                "sqlstate": exc.sqlstate,
                "nombre_vu": ctx["nombre_vu"],
                "parti": False,
                "etat": _lire_etat(),
                "message": str(exc),
            },
        )
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={
                "tx": tx_name,
                "medecin": nom,
                "run_id": run_id,
                "isolation": isolation_norm,
                "issue": "abort",
                "sqlstate": None,
                "nombre_vu": ctx["nombre_vu"],
                "parti": False,
                "message": str(exc),
            },
        )


@app.post("/medecins/{nom}/quitter_corrige")
def quitter_garde_corrige(
    nom: str,
    think_time_ms: int = Query(default=0, ge=0),
    run_id: str = Query(default="default"),
    tx: str | None = Query(default=None),
) -> JSONResponse:
    """Version corrigée : SERIALIZABLE avec jusqu'à 3 tentatives sur SQLSTATE 40001."""
    col, tx_base = _get_collector_and_tx(run_id, tx)
    tx_tentatives: list[str] = []
    dernier_sqlstate: str | None = None
    dernier_message: str | None = None

    for tentative in range(1, MAX_TENTATIVES_CORRIGE + 1):
        tx_effectif = tx_base if tentative == 1 else f"{tx_base}#{tentative}"
        tx_tentatives.append(tx_effectif)
        ctx: dict[str, Any] = {"nombre_vu": None}
        try:
            nombre_vu, parti = _executer_tentative_quitter(
                col=col,
                tx_name=tx_effectif,
                nom=nom,
                isolation="SERIALIZABLE",
                think_time_ms=think_time_ms,
                ctx=ctx,
            )
            return JSONResponse(
                status_code=200,
                content={
                    "tx": tx_base,
                    "tx_effectif": tx_effectif,
                    "tx_tentatives": tx_tentatives,
                    "medecin": nom,
                    "run_id": run_id,
                    "isolation": "SERIALIZABLE",
                    "issue": "commit",
                    "sqlstate": None,
                    "nombre_vu": nombre_vu,
                    "parti": parti,
                    "tentatives": tentative,
                    "etat": _lire_etat(),
                },
            )
        except psycopg.Error as exc:
            dernier_sqlstate = exc.sqlstate
            dernier_message = str(exc)
            if exc.sqlstate == "40001" and tentative < MAX_TENTATIVES_CORRIGE:
                time.sleep(random.uniform(0.01, 0.05) * tentative)
                continue
            status_code = 409 if exc.sqlstate == "40001" else 500
            return JSONResponse(
                status_code=status_code,
                content={
                    "tx": tx_base,
                    "tx_effectif": tx_effectif,
                    "tx_tentatives": tx_tentatives,
                    "medecin": nom,
                    "run_id": run_id,
                    "isolation": "SERIALIZABLE",
                    "issue": "abort",
                    "sqlstate": dernier_sqlstate,
                    "nombre_vu": ctx["nombre_vu"],
                    "parti": False,
                    "tentatives": tentative,
                    "etat": _lire_etat(),
                    "message": dernier_message,
                },
            )
        except Exception as exc:
            return JSONResponse(
                status_code=500,
                content={
                    "tx": tx_base,
                    "tx_effectif": tx_effectif,
                    "tx_tentatives": tx_tentatives,
                    "medecin": nom,
                    "run_id": run_id,
                    "isolation": "SERIALIZABLE",
                    "issue": "abort",
                    "sqlstate": None,
                    "nombre_vu": ctx["nombre_vu"],
                    "parti": False,
                    "tentatives": tentative,
                    "message": str(exc),
                },
            )

    return JSONResponse(
        status_code=409,
        content={
            "tx": tx_base,
            "tx_tentatives": tx_tentatives,
            "medecin": nom,
            "run_id": run_id,
            "isolation": "SERIALIZABLE",
            "issue": "abort",
            "sqlstate": dernier_sqlstate,
            "tentatives": MAX_TENTATIVES_CORRIGE,
            "etat": _lire_etat(),
            "message": dernier_message,
        },
    )


@app.post("/runs/{run_id}/dump")
def dump_run(run_id: str) -> dict[str, Any]:
    """Écrit l'historique collecté pour run_id dans results/histories/{run_id}.jsonl."""
    _valider_run_id(run_id)
    with _collectors_lock:
        col = _collectors.get(run_id)
    if col is None:
        raise HTTPException(status_code=404, detail=f"run_id inconnu : {run_id}")
    chemin = col.dump(HISTORIES_DIR / f"{run_id}.jsonl")
    return {
        "run_id": run_id,
        "chemin": str(chemin),
        "nb_events": len(col.events),
    }


@app.delete("/runs/{run_id}")
def delete_run(run_id: str) -> dict[str, Any]:
    """Supprime le collecteur en mémoire associé à run_id (utile avant réexécution)."""
    _valider_run_id(run_id)
    with _collectors_lock:
        existed = _collectors.pop(run_id, None) is not None
        _tx_counters.pop(run_id, None)
    return {"run_id": run_id, "supprime": existed}

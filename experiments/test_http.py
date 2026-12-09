"""
experiments/test_http.py — Test HTTP concurrent du write skew (Membre 2, WebIsoDetect).

Lance l'API FastAPI si elle ne répond pas déjà, remet la base à zéro via POST /reset,
envoie deux requêtes HTTP simultanées (threads + barrière) pour Alami et Bennani,
affiche les deux réponses HTTP, l'état final, et sauvegarde l'historique JSONL.

Exemples :
    python -m experiments.test_http --isolation "REPEATABLE READ"
    python -m experiments.test_http --isolation SERIALIZABLE
    python -m experiments.test_http --corrige
    python -m experiments.test_http --isolation "REPEATABLE READ" --repetitions 5
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_URL = "http://127.0.0.1:8000"


def api_est_prete(base_url: str, timeout: float = 1.0) -> bool:
    try:
        r = requests.get(f"{base_url}/etat", timeout=timeout)
        return r.status_code == 200
    except requests.RequestException:
        return False


def demarrer_api_si_besoin(base_url: str) -> subprocess.Popen[str] | None:
    if api_est_prete(base_url):
        return None

    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8000
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        host,
        "--port",
        str(port),
        "--log-level",
        "warning",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            sortie = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(
                f"Échec du démarrage de uvicorn (code {proc.returncode}) :\n{sortie}"
            )
        if api_est_prete(base_url, timeout=0.5):
            return proc
        time.sleep(0.2)

    proc.terminate()
    raise RuntimeError(f"L'API sur {base_url} n'a pas répondu dans les 15 secondes.")


def executer_paire(
    base_url: str,
    isolation: str,
    think_time_ms: int,
    run_id: str,
    corrige: bool,
) -> dict[str, Any]:
    requests.post(f"{base_url}/reset", timeout=5.0).raise_for_status()
    requests.delete(f"{base_url}/runs/{run_id}", timeout=5.0)

    barrier = threading.Barrier(2, timeout=15.0)
    reponses: dict[str, tuple[int, dict[str, Any]]] = {}
    erreurs: dict[str, str] = {}

    def worker(tx: str, nom: str) -> None:
        endpoint = (
            f"{base_url}/medecins/{nom}/quitter_corrige"
            if corrige
            else f"{base_url}/medecins/{nom}/quitter"
        )
        params: dict[str, Any] = {
            "think_time_ms": think_time_ms,
            "run_id": run_id,
            "tx": tx,
        }
        if not corrige:
            params["isolation"] = isolation
        try:
            barrier.wait()
            resp = requests.post(endpoint, params=params, timeout=30.0)
            try:
                body = resp.json()
            except ValueError:
                body = {"raw": resp.text}
            reponses[tx] = (resp.status_code, body)
        except Exception as exc:  # pragma: no cover - diagnostic réseau/thread
            erreurs[tx] = repr(exc)

    threads = [
        threading.Thread(target=worker, args=("T1", "Alami")),
        threading.Thread(target=worker, args=("T2", "Bennani")),
    ]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    if erreurs:
        raise RuntimeError(f"Erreur client pendant la paire {run_id} : {erreurs}")

    etat_resp = requests.get(f"{base_url}/etat", timeout=5.0)
    etat_resp.raise_for_status()
    etat_final = etat_resp.json()

    dump_resp = requests.post(f"{base_url}/runs/{run_id}/dump", timeout=5.0)
    dump_resp.raise_for_status()
    dump_info = dump_resp.json()

    return {
        "run_id": run_id,
        "reponses": reponses,
        "etat_final": etat_final,
        "dump": dump_info,
    }


def _tag_mode(isolation: str, corrige: bool) -> str:
    if corrige:
        return "CORR"
    return "".join(w[0] for w in isolation.upper().split())


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Envoie deux requêtes HTTP simultanées (Alami et Bennani) vers l'API M2."
    )
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument(
        "--isolation",
        default="REPEATABLE READ",
        help="READ COMMITTED, REPEATABLE READ ou SERIALIZABLE (ignoré si --corrige).",
    )
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument(
        "--corrige",
        action="store_true",
        help="Utilise /medecins/{nom}/quitter_corrige (SERIALIZABLE + réessai 40001).",
    )
    parser.add_argument("--think-time-ms", type=int, default=500)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args()

    if args.repetitions < 1:
        raise SystemExit("--repetitions doit être >= 1.")

    base_url = args.url.rstrip("/")
    proc = demarrer_api_si_besoin(base_url)
    if proc is not None:
        print(f"API démarrée automatiquement sur {base_url} (pid={proc.pid})")
    else:
        print(f"API déjà active sur {base_url}")

    tag = _tag_mode(args.isolation, args.corrige)
    casses = 0
    respectes = 0
    nb_200 = 0
    nb_409 = 0
    nb_autres = 0

    try:
        for idx in range(1, args.repetitions + 1):
            if args.run_id:
                run_id = args.run_id if args.repetitions == 1 else f"{args.run_id}-{idx:02d}"
            else:
                run_id = f"WS-HTTP-{tag}-{idx:02d}"

            res = executer_paire(
                base_url=base_url,
                isolation=args.isolation,
                think_time_ms=args.think_time_ms,
                run_id=run_id,
                corrige=args.corrige,
            )

            print(f"\n=== Exécution {idx}/{args.repetitions} (run_id={run_id}) ===")
            for tx in ("T1", "T2"):
                status, body = res["reponses"][tx]
                if status == 200:
                    nb_200 += 1
                elif status == 409:
                    nb_409 += 1
                else:
                    nb_autres += 1
                print(f"{tx} -> HTTP {status} : {json.dumps(body, ensure_ascii=False)}")

            etat = res["etat_final"]
            ok = bool(etat["invariant_respecte"])
            if ok:
                respectes += 1
            else:
                casses += 1
            statut_inv = "RESPECTÉ" if ok else "CASSÉ"
            print(
                f"État final : de_garde={etat['de_garde']} | invariant {statut_inv} | {etat['gardes']}"
            )
            print(
                f"Historique sauvegardé : {res['dump']['chemin']} ({res['dump']['nb_events']} opérations)"
            )

        if args.repetitions > 1:
            mode_label = "quitter_corrige (SERIALIZABLE + retry)" if args.corrige else args.isolation
            print(
                f"\n=== Résumé ({args.repetitions} répétitions, mode={mode_label}) ==="
            )
            print(
                f"Invariant cassé : {casses}/{args.repetitions} | Invariant respecté : {respectes}/{args.repetitions}"
            )
            print(f"Réponses HTTP : 200={nb_200}, 409(40001)={nb_409}, autres={nb_autres}")
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()

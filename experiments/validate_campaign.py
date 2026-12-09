"""
WebIsoDetect - Validation des campagnes experimentales M1.

Ce programme verifie la coherence entre les resultats CSV
et les historiques JSONL produits par le collecteur M3.

Il ne se connecte pas a PostgreSQL et ne modifie aucune donnee.
"""

import argparse
import csv
import json

from collections import Counter
from pathlib import Path


def verifier(condition, message):
    """Interrompre la validation si une condition est fausse."""

    if not condition:
        raise RuntimeError(message)


def validate_campaign(csv_path):
    """Verifier les resultats d'une campagne experimentale."""

    # Lire toutes les lignes du fichier CSV.
    with csv_path.open("r", encoding="utf-8", newline="") as fichier:
        resultats = list(csv.DictReader(fichier))

    # Refuser une campagne vide.
    verifier(len(resultats) > 0, "Campagne vide")

    # Memoriser les identifiants deja rencontres.
    run_ids = set()

    # Compter les essais par scenario.
    scenarios = Counter()

    # Parcourir les essais.
    for ligne in resultats:

        run_id = ligne["run_id"]

        # Verifier l'unicite des identifiants.
        verifier(
            run_id not in run_ids,
            f"{run_id} : identifiant duplique"
        )

        run_ids.add(run_id)

        # Accepter les chemins Windows et Linux.
        chemin = Path(
            ligne["historique"].replace("\\", "/")
        )

        # Verifier l'existence de l'historique.
        verifier(
            chemin.is_file(),
            f"{run_id} : historique introuvable"
        )

        # Charger les evenements JSONL.
        with chemin.open("r", encoding="utf-8") as fichier:
            events = [
                json.loads(event)
                for event in fichier
                if event.strip()
            ]

        # Verifier le nombre d'evenements.
        verifier(
            len(events) == int(ligne["nb_evenements"]),
            f"{run_id} : nombre d'evenements incorrect"
        )

        # Verifier les numeros de sequence.
        verifier(
            [e["seq"] for e in events]
            == list(range(1, len(events) + 1)),
            f"{run_id} : sequence incorrecte"
        )

        # Verifier les identifiants des evenements.
        verifier(
            all(e["run_id"] == run_id for e in events),
            f"{run_id} : identifiant incoherent"
        )

        # Verifier le niveau d'isolation.
        verifier(
            all(
                e["isolation"] == ligne["isolation"]
                for e in events
            ),
            f"{run_id} : isolation incoherente"
        )

        # Compter les validations et les abandons.
        operations = Counter(e["op"] for e in events)

        verifier(
            operations["c"] == int(ligne["nb_commits"]),
            f"{run_id} : nombre de commits incorrect"
        )

        verifier(
            operations["a"] == int(ligne["nb_aborts"]),
            f"{run_id} : nombre d'aborts incorrect"
        )

        # Verifier que chaque transaction possede une issue.
        for tx in ("T1", "T2"):

            terminaisons = [
                e for e in events
                if e["tx"] == tx
                and e["op"] in ("c", "a")
            ]

            verifier(
                len(terminaisons) == 1,
                f"{run_id} : terminaison incorrecte pour {tx}"
            )

            event = terminaisons[0]

            issue = (
                "commit"
                if event["op"] == "c"
                else f"abort ({event['sqlstate']})"
            )

            verifier(
                issue == ligne[tx.lower()],
                f"{run_id} : issue incoherente pour {tx}"
            )

        # Compter les erreurs de serialisation.
        nb_40001 = sum(
            e["op"] == "a" and e["sqlstate"] == "40001"
            for e in events
        )

        verifier(
            nb_40001 == int(ligne["nb_40001"]),
            f"{run_id} : nombre de 40001 incorrect"
        )

        # Verifier la coherence de l'invariant dans le CSV.
        invariant = int(ligne["nb_de_garde"]) >= 1

        verifier(
            str(invariant) == ligne["invariant_ok"],
            f"{run_id} : invariant incoherent"
        )

        # Comptabiliser l'essai valide.
        scenarios[ligne["scenario"]] += 1

        print(f"[OK] {run_id}")

    # Afficher le bilan de validation.
    print("\nValidation terminee.")
    print("Essais verifies :", len(resultats))

    for scenario, nombre in sorted(scenarios.items()):
        print(f"Scenario {scenario} : {nombre} essai(s)")

    print("Tous les controles sont satisfaits.")


def main():

    parser = argparse.ArgumentParser(
        description="Validation des campagnes M1"
    )

    parser.add_argument(
        "csv_path",
        type=Path,
        help="Chemin du fichier CSV a verifier"
    )

    args = parser.parse_args()

    validate_campaign(args.csv_path)


if __name__ == "__main__":
    main()
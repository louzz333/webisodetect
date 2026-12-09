"""
WebIsoDetect - Analyse statistique des campagnes M1.

Ce programme exploite les CSV produits par run_scenario.py.
Il calcule les indicateurs par scenario et genere les graphiques.

Aucune connexion a PostgreSQL n'est necessaire.
"""

import argparse
import csv

from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt

from experiments.validate_campaign import validate_campaign


def calculer_statistiques(resultats):
    """Calculer les indicateurs pour chaque scenario."""

    # Regrouper les essais selon leur scenario.
    groupes = defaultdict(list)

    for ligne in resultats:
        groupes[ligne["scenario"]].append(ligne)

    synthese = []

    # Analyser chaque groupe separement.
    for scenario, lignes in sorted(groupes.items()):

        nb_essais = len(lignes)

        # Additionner les commits de tous les essais.
        commits = sum(
            int(l["nb_commits"]) for l in lignes
        )

        # Additionner les abandons.
        aborts = sum(
            int(l["nb_aborts"]) for l in lignes
        )

        nb_transactions = commits + aborts

        # Compter les erreurs de serialisation.
        nb_40001 = sum(
            int(l["nb_40001"]) for l in lignes
        )

        # Compter les essais contenant un abandon.
        essais_avec_abandon = sum(
            int(l["nb_aborts"]) > 0 for l in lignes
        )

        # Compter les violations de l'invariant.
        violations = sum(
            l["invariant_ok"] == "False"
            for l in lignes
        )

        # Compter les abandons individuels.
        aborts_t1 = sum(
            l["t1"].startswith("abort")
            for l in lignes
        )

        aborts_t2 = sum(
            l["t2"].startswith("abort")
            for l in lignes
        )

        # Calculer le nombre moyen de medecins de garde.
        moyenne_gardes = sum(
            int(l["nb_de_garde"]) for l in lignes
        ) / nb_essais

        # Compter les evenements enregistres.
        nb_evenements = sum(
            int(l["nb_evenements"]) for l in lignes
        )

        # Distinguer les anomalies non testees.
        lectures_testees = [
            l for l in lignes
            if l["lecture_non_repetable"] != ""
        ]

        lectures_non_repetables = sum(
            l["lecture_non_repetable"] == "True"
            for l in lectures_testees
        )

        # Construire une ligne du tableau de synthese.
        synthese.append({
            "scenario": scenario,
            "isolation": lignes[0]["isolation"],
            "nb_essais": nb_essais,
            "nb_transactions": nb_transactions,
            "nb_commits": commits,
            "nb_aborts": aborts,
            "nb_40001": nb_40001,
            "aborts_t1": aborts_t1,
            "aborts_t2": aborts_t2,
            "taux_commit_pct": round(
                commits / nb_transactions * 100, 2
            ),
            "taux_abandon_pct": round(
                aborts / nb_transactions * 100, 2
            ),
            "taux_essais_avec_abandon_pct": round(
                essais_avec_abandon / nb_essais * 100, 2
            ),
            "nb_violations": violations,
            "taux_violation_pct": round(
                violations / nb_essais * 100, 2
            ),
            "moyenne_gardes": round(moyenne_gardes, 2),
            "nb_evenements": nb_evenements,
            "lectures_non_repetables": (
                lectures_non_repetables
                if lectures_testees else None
            )
        })

    return synthese


def exporter_synthese(synthese, dossier):
    """Enregistrer les statistiques dans un fichier CSV."""

    chemin = dossier / "synthese.csv"

    with chemin.open(
        "x", encoding="utf-8", newline=""
    ) as fichier:

        writer = csv.DictWriter(
            fichier,
            fieldnames=list(synthese[0])
        )

        writer.writeheader()
        writer.writerows(synthese)

    print("Synthese CSV :", chemin)


def generer_graphiques(synthese, dossier):
    """Generer les graphiques comparatifs A, B et C."""

    # Exclure D : son protocole est different.
    donnees = [
        l for l in synthese
        if l["scenario"] in ("A", "B", "C")
    ]

    if not donnees:
        return

    labels = [
        f'{l["scenario"]}\n{l["isolation"]}'
        for l in donnees
    ]

    commits = [
        l["taux_commit_pct"] for l in donnees
    ]

    aborts = [
        l["taux_abandon_pct"] for l in donnees
    ]

    violations = [
        l["taux_violation_pct"] for l in donnees
    ]

    # Graphique 1 : issues des transactions.
    fig, ax = plt.subplots(figsize=(9, 5))

    barres_commits = ax.bar(
        labels, commits, label="Commit"
    )

    barres_aborts = ax.bar(
        labels, aborts, bottom=commits, label="Abort"
    )

    ax.bar_label(
        barres_commits,
        labels=[f"{v:.0f} %" if v else "" for v in commits],
        label_type="center"
    )

    ax.bar_label(
        barres_aborts,
        labels=[f"{v:.0f} %" if v else "" for v in aborts],
        label_type="center"
    )

    ax.set_title("Issues des transactions par niveau d'isolation")
    ax.set_ylabel("Pourcentage des transactions")
    ax.set_ylim(0, 110)
    ax.legend()

    fig.tight_layout()

    fig.savefig(
        dossier / "issues_transactions.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)

    # Graphique 2 : violation de l'invariant.
    fig, ax = plt.subplots(figsize=(9, 5))

    barres = ax.bar(labels, violations)

    ax.bar_label(
        barres,
        labels=[f"{v:.0f} %" for v in violations],
        padding=4
    )

    ax.set_title("Taux de violation de l'invariant métier")
    ax.set_ylabel("Pourcentage des essais")
    ax.set_ylim(0, 115)

    fig.tight_layout()

    fig.savefig(
        dossier / "violations_invariant.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)

    print("Graphiques enregistres dans :", dossier)


def main():

    # Recuperer le chemin de la campagne.
    parser = argparse.ArgumentParser(
        description="Analyse statistique des campagnes M1"
    )

    parser.add_argument("csv_path", type=Path)

    args = parser.parse_args()

    # Valider les donnees avant toute analyse.
    validate_campaign(args.csv_path)

    # Charger les resultats experimentaux.
    with args.csv_path.open(
        "r", encoding="utf-8", newline=""
    ) as fichier:

        resultats = list(csv.DictReader(fichier))

    # Calculer les statistiques.
    synthese = calculer_statistiques(resultats)

    # Creer un dossier propre a la campagne.
    dossier = (
        Path("results/analysis")
        / args.csv_path.stem
    )

    # Refuser d'ecraser une analyse existante.
    dossier.mkdir(parents=True, exist_ok=False)

    exporter_synthese(synthese, dossier)

    generer_graphiques(synthese, dossier)

    # Afficher les principaux indicateurs.
    print("\n=== SYNTHESE EXPERIMENTALE ===")

    for ligne in synthese:

        print(
            f'Scenario {ligne["scenario"]} : '
            f'{ligne["nb_essais"]} essais | '
            f'{ligne["nb_commits"]} commits | '
            f'{ligne["nb_aborts"]} abandons | '
            f'{ligne["taux_violation_pct"]} % de violations'
        )


if __name__ == "__main__":
    main()
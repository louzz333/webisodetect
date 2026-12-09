"""
WebIsoDetect - M1 : tests de l'analyse statistique.

OBJECTIF
Vérifier l'exactitude des calculs statistiques ainsi que
la production des fichiers de synthèse et des graphiques.

TESTS COUVERTS (8)
1. Regroupement des essais par scénario.
2. Comptage des transactions et des événements.
3. Calcul des pourcentages et de leurs dénominateurs.
4. Violations de l'invariant et moyenne des gardes.
5. Répartition des abandons entre T1 et T2.
6. Distinction entre anomalie absente et non mesurée.
7. Création et contenu du CSV de synthèse.
8. Création des graphiques et vérification de leur
   signature binaire PNG.

TECHNIQUES UTILISÉES
Données synthétiques :
    Construire des essais dont les résultats attendus
    peuvent être calculés manuellement.

Fixtures :
    Préparer les données et les statistiques nécessaires
    à chaque test.

Matplotlib Agg :
    Générer les images sans ouvrir de fenêtre graphique.

tmp_path :
    Enregistrer les fichiers de test dans un répertoire
    temporaire indépendant des résultats officiels.

EXÉCUTION
python -m pytest tests/test_m1_analysis.py -v

LIMITES
Les tests vérifient les calculs sur les exemples choisis.

La vérification de la signature PNG ne garantit pas
l'exactitude visuelle de toutes les annotations.

Ces tests ne nécessitent aucune connexion PostgreSQL
et ne remplacent pas les expériences scientifiques réelles.
"""

import csv

import matplotlib
import pytest

# Utiliser un moteur graphique sans interface graphique.
matplotlib.use("Agg")

from experiments.analyze_campaign import (
    calculer_statistiques,
    exporter_synthese,
    generer_graphiques
)


def creer_ligne(
    scenario,
    isolation,
    t1,
    t2,
    nb_gardes,
    nb_evenements,
    lecture=""
):
    """Construire une ligne CSV fictive."""

    issues = [t1, t2]

    # Reproduire le format textuel des valeurs CSV.
    return {
        "scenario": scenario,
        "isolation": isolation,
        "t1": t1,
        "t2": t2,
        "nb_commits": str(
            sum(i == "commit" for i in issues)
        ),
        "nb_aborts": str(
            sum(i.startswith("abort") for i in issues)
        ),
        "nb_40001": str(
            sum(i == "abort (40001)" for i in issues)
        ),
        "nb_de_garde": str(nb_gardes),
        "invariant_ok": str(nb_gardes >= 1),
        "nb_evenements": str(nb_evenements),
        "lecture_non_repetable": lecture
    }


@pytest.fixture
def resultats_fictifs():
    """Construire six essais synthetiques."""

    return [
        creer_ligne(
            "A", "REPEATABLE READ",
            "commit", "commit", 0, 8
        ),
        creer_ligne(
            "A", "REPEATABLE READ",
            "commit", "commit", 0, 8
        ),
        creer_ligne(
            "B", "SERIALIZABLE",
            "abort (40001)", "commit", 1, 8
        ),
        creer_ligne(
            "B", "SERIALIZABLE",
            "commit", "abort (40001)", 1, 8
        ),
        creer_ligne(
            "C", "READ COMMITTED",
            "commit", "commit", 0, 8
        ),
        creer_ligne(
            "D", "READ COMMITTED",
            "commit", "commit", 1, 5,
            lecture="True"
        )
    ]


@pytest.fixture
def synthese(resultats_fictifs):
    """Calculer les statistiques pour les tests."""

    lignes = calculer_statistiques(resultats_fictifs)

    # Indexer les resultats par scenario.
    return {
        ligne["scenario"]: ligne
        for ligne in lignes
    }


def test_regroupement_scenarios(synthese):
    """Verifier le regroupement des essais."""

    assert set(synthese) == {"A", "B", "C", "D"}

    assert synthese["A"]["nb_essais"] == 2
    assert synthese["B"]["nb_essais"] == 2
    assert synthese["C"]["nb_essais"] == 1
    assert synthese["D"]["nb_essais"] == 1


def test_comptage_transactions(synthese):
    """Verifier les nombres de commits et d'abandons."""

    assert synthese["A"]["nb_transactions"] == 4
    assert synthese["A"]["nb_commits"] == 4
    assert synthese["A"]["nb_aborts"] == 0

    assert synthese["B"]["nb_transactions"] == 4
    assert synthese["B"]["nb_commits"] == 2
    assert synthese["B"]["nb_aborts"] == 2
    assert synthese["B"]["nb_40001"] == 2

    # Verifier le nombre total d'evenements.
    assert sum(
        ligne["nb_evenements"]
        for ligne in synthese.values()
    ) == 45


def test_calcul_pourcentages(synthese):
    """Verifier les differents taux statistiques."""

    assert synthese["A"]["taux_commit_pct"] == 100.0

    assert synthese["B"]["taux_commit_pct"] == 50.0
    assert synthese["B"]["taux_abandon_pct"] == 50.0

    # Chaque essai B contient un abandon.
    assert (
        synthese["B"]["taux_essais_avec_abandon_pct"]
        == 100.0
    )


def test_violations_invariant(synthese):
    """Verifier les violations et le nombre moyen de gardes."""

    assert synthese["A"]["nb_violations"] == 2
    assert synthese["A"]["taux_violation_pct"] == 100.0

    assert synthese["B"]["nb_violations"] == 0
    assert synthese["B"]["taux_violation_pct"] == 0.0

    assert synthese["C"]["taux_violation_pct"] == 100.0
    assert synthese["D"]["taux_violation_pct"] == 0.0

    assert synthese["A"]["moyenne_gardes"] == 0.0
    assert synthese["B"]["moyenne_gardes"] == 1.0


def test_repartition_abandons(synthese):
    """Verifier les abandons individuels de T1 et T2."""

    assert synthese["B"]["aborts_t1"] == 1
    assert synthese["B"]["aborts_t2"] == 1

    assert synthese["A"]["aborts_t1"] == 0
    assert synthese["A"]["aborts_t2"] == 0


def test_lectures_non_repetables(
    synthese, resultats_fictifs
):
    """Distinguer anomalie absente et anomalie non testee."""

    # L'anomalie n'est pas recherchee dans A, B et C.
    assert synthese["A"]["lectures_non_repetables"] is None
    assert synthese["B"]["lectures_non_repetables"] is None
    assert synthese["C"]["lectures_non_repetables"] is None

    # Une anomalie est detectee dans D.
    assert synthese["D"]["lectures_non_repetables"] == 1

    # Simuler une lecture repetable.
    ligne = resultats_fictifs[-1].copy()
    ligne["lecture_non_repetable"] = "False"

    resultat = calculer_statistiques([ligne])

    # L'anomalie a ete recherchee mais n'est pas detectee.
    assert resultat[0]["lectures_non_repetables"] == 0


def test_export_csv(synthese, tmp_path):
    """Verifier la creation et le contenu du CSV."""

    exporter_synthese(
        list(synthese.values()),
        tmp_path
    )

    chemin = tmp_path / "synthese.csv"

    assert chemin.is_file()

    with chemin.open(
        "r", encoding="utf-8", newline=""
    ) as fichier:

        lignes = list(csv.DictReader(fichier))

    assert len(lignes) == 4

    groupes = {
        ligne["scenario"]: ligne
        for ligne in lignes
    }

    assert groupes["B"]["nb_commits"] == "2"
    assert groupes["B"]["taux_abandon_pct"] == "50.0"
    assert groupes["A"]["lectures_non_repetables"] == ""


def test_generation_graphiques(synthese, tmp_path):
    """Verifier la creation des deux fichiers PNG."""

    generer_graphiques(
        list(synthese.values()),
        tmp_path
    )

    for nom in (
        "issues_transactions.png",
        "violations_invariant.png"
    ):

        chemin = tmp_path / nom

        assert chemin.is_file()
        assert chemin.stat().st_size > 0

        # Verifier la signature binaire du format PNG.
        with chemin.open("rb") as fichier:

            assert fichier.read(8) == b"\x89PNG\r\n\x1a\n"
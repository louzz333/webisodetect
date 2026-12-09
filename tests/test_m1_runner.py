"""
WebIsoDetect - M1 : tests unitaires du runner expérimental.

OBJECTIF
Vérifier le comportement logiciel du runner indépendamment
de l'exécution réelle des transactions PostgreSQL.

TESTS COUVERTS (13)

1. Configuration des niveaux d'isolation.
2. Format des identifiants expérimentaux.
3. Absence de collision sur 1000 identifiants générés.
4. Arguments par défaut.
5. Arguments personnalisés.
6. Rejet des répétitions invalides.
7. Rejet des scénarios inconnus.
8. Création du journal des incidents techniques.
9. Conservation des incidents précédents.
10. Interruption de la campagne après une erreur.
11. Configuration des 61 essais par défaut.
12. Transmission d'un DSN personnalisé.
13. Conservation des résultats précédant un incident.

TECHNIQUES UTILISÉES
assert :
    Comparer un résultat obtenu à un résultat attendu.

monkeypatch :
    Modifier temporairement les arguments du programme
    ou remplacer une fonction par une simulation.

tmp_path :
    Créer des fichiers temporaires sans toucher aux
    résultats expérimentaux officiels.

pytest.raises :
    Vérifier qu'une exception attendue est déclenchée.

EXÉCUTION
python -m pytest tests/test_m1_runner.py -v

LIMITES
Ces tests ne se connectent pas à PostgreSQL.
Ils ne démontrent pas directement la présence ou l'absence
d'une anomalie transactionnelle.

Le test des identifiants vérifie un échantillon de 1000
générations, sans garantir une unicité absolue.
"""

import sys

import pytest
import json
import csv

from experiments import run_scenario

from experiments.run_scenario import (
    SCENARIOS,
    generate_run_id,
    parse_args
)


def test_niveaux_isolation():
    """Verifier les niveaux d'isolation des quatre scenarios."""

    assert SCENARIOS["A"] == "REPEATABLE READ"
    assert SCENARIOS["B"] == "SERIALIZABLE"
    assert SCENARIOS["C"] == "READ COMMITTED"
    assert SCENARIOS["D"] == "READ COMMITTED"


def test_format_run_id():
    """Verifier le prefixe et la longueur des identifiants."""

    run_id = generate_run_id("A")

    assert run_id.startswith("M1-A-RR-")

    identifiant = run_id.split("-")[-1]

    assert len(identifiant) == 12

    assert all(
        caractere in "0123456789abcdef"
        for caractere in identifiant
    )


def test_unicite_run_id():
    """Verifier l'absence de collision sur 1000 generations."""

    identifiants = {
        generate_run_id("B")
        for _ in range(1000)
    }

    assert len(identifiants) == 1000


def test_arguments_par_defaut(monkeypatch):
    """Verifier la configuration utilisee sans argument."""

    monkeypatch.setattr(
        sys,
        "argv",
        ["run_scenario.py"]
    )

    args = parse_args()

    assert args.scenario == "ALL"
    assert args.repetitions is None
    assert args.ask_password is False


def test_arguments_personnalises(monkeypatch):
    """Verifier la lecture des arguments personnalises."""

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_scenario.py",
            "--scenario", "B",
            "--repetitions", "5",
            "--ask-password"
        ]
    )

    args = parse_args()

    assert args.scenario == "B"
    assert args.repetitions == 5
    assert args.ask_password is True


def test_repetitions_invalides(monkeypatch):
    """Verifier le rejet d'un nombre de repetitions nul."""

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_scenario.py",
            "--scenario", "A",
            "--repetitions", "0"
        ]
    )

    with pytest.raises(SystemExit) as erreur:
        parse_args()

    assert erreur.value.code == 2


def test_scenario_invalide(monkeypatch):
    """Verifier le rejet d'un scenario inexistant."""

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_scenario.py",
            "--scenario", "Z"
        ]
    )

    with pytest.raises(SystemExit) as erreur:
        parse_args()

    assert erreur.value.code == 2

def test_enregistrement_erreur(tmp_path):
    """Verifier la creation d'un journal technique."""

    run_scenario.enregistrer_erreur(
        dossier=tmp_path,
        campaign_id="TEST",
        scenario="B",
        repetition=1,
        run_id="TEST-B",
        erreur=RuntimeError("Erreur simulee")
    )

    chemin = tmp_path / "TEST-errors.jsonl"

    assert chemin.is_file()

    evenement = json.loads(
        chemin.read_text(encoding="utf-8")
    )

    assert evenement["scenario"] == "B"
    assert evenement["repetition"] == 1
    assert evenement["run_id"] == "TEST-B"
    assert evenement["type_erreur"] == "RuntimeError"
    assert evenement["sqlstate"] is None

def test_conservation_erreurs(tmp_path):
    """Verifier que les nouveaux incidents sont ajoutes."""

    for numero in (1, 2):

        run_scenario.enregistrer_erreur(
            dossier=tmp_path,
            campaign_id="TEST",
            scenario="A",
            repetition=numero,
            run_id=f"TEST-A-{numero}",
            erreur=RuntimeError("Incident fictif")
        )

    chemin = tmp_path / "TEST-errors.jsonl"

    lignes = chemin.read_text(
        encoding="utf-8"
    ).splitlines()

    assert len(lignes) == 2

    assert json.loads(lignes[0])["repetition"] == 1
    assert json.loads(lignes[1])["repetition"] == 2

def test_interruption_campagne(tmp_path, monkeypatch):
    """Verifier l'arret apres une erreur technique."""

    # Isoler tous les fichiers dans le dossier temporaire.
    monkeypatch.chdir(tmp_path)

    appels = []

    # Remplacer temporairement l'execution PostgreSQL.
    def experience_en_echec(config, isolation, run_id):

        appels.append(run_id)

        raise RuntimeError("Erreur technique simulee")

    monkeypatch.setattr(
        run_scenario,
        "run_experiment",
        experience_en_echec
    )

    # La campagne doit propager l'erreur.
    with pytest.raises(
        RuntimeError,
        match="Erreur technique simulee"
    ):

        run_scenario.run_campaign(
            config={},
            scenarios=["A"],
            repetitions={"A": 3}
        )

    # Aucun essai suivant ne doit etre execute.
    assert len(appels) == 1

    dossier = tmp_path / "results" / "campaigns"

    journaux = list(
        dossier.glob("*-errors.jsonl")
    )

    assert len(journaux) == 1

    evenement = json.loads(
        journaux[0].read_text(encoding="utf-8")
    )

    assert evenement["scenario"] == "A"
    assert evenement["repetition"] == 1

    # Le CSV doit exister sans faux resultat experimental.
    fichiers_csv = list(dossier.glob("*.csv"))

    assert len(fichiers_csv) == 1

    lignes = fichiers_csv[0].read_text(
        encoding="utf-8"
    ).splitlines()

    # Seul l'en-tete doit etre present.
    assert len(lignes) == 1

def test_campagne_par_defaut(monkeypatch):
    """Verifier la configuration de la campagne officielle."""

    # Dictionnaire contenant les arguments transmis.
    captured = {}

    # Simuler la campagne sans executer PostgreSQL.
    def fausse_campagne(config, scenarios, repetitions):

        captured["config"] = config
        captured["scenarios"] = scenarios
        captured["repetitions"] = repetitions

    # Remplacer temporairement la vraie campagne.
    monkeypatch.setattr(
        run_scenario,
        "run_campaign",
        fausse_campagne
    )

    # Simuler une execution sans argument.
    monkeypatch.setattr(
        sys,
        "argv",
        ["run_scenario.py"]
    )

    # Executer la fonction principale.
    run_scenario.main()

    # Verifier les scenarios selectionnes.
    assert captured["scenarios"] == ["A", "B", "C", "D"]

    # Verifier le nombre de repetitions.
    assert captured["repetitions"] == {
        "A": 20,
        "B": 20,
        "C": 20,
        "D": 1
    }

    # Verifier le nombre total d'essais.
    assert sum(captured["repetitions"].values()) == 61

    # Verifier l'absence de mot de passe explicitement fourni.
    assert "password" not in captured["config"]

def test_transmission_dsn(monkeypatch):
    """Verifier la transmission du DSN a la campagne."""

    captured = {}

    # DSN fictif utilise uniquement pour le test.
    dsn = (
        "host=localhost port=9999 "
        "dbname=test_db user=test_user"
    )

    def fausse_campagne(config, scenarios, repetitions):

        captured["config"] = config
        captured["scenarios"] = scenarios
        captured["repetitions"] = repetitions

    monkeypatch.setattr(
        run_scenario,
        "run_campaign",
        fausse_campagne
    )

    # Simuler les arguments transmis par M5.
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_scenario.py",
            "--dsn", dsn,
            "--scenario", "B",
            "--repetitions", "3"
        ]
    )

    run_scenario.main()

    # Verifier la transmission des parametres.
    assert captured["config"]["conninfo"] == dsn

    assert captured["scenarios"] == ["B"]

    assert captured["repetitions"] == {"B": 3}

    assert captured["config"]["autocommit"] is True

def test_conservation_resultats(monkeypatch, tmp_path):
    """Verifier la conservation des essais deja termines."""

    # Isoler les fichiers produits pendant le test.
    monkeypatch.chdir(tmp_path)

    appels = []

    def experience_simulee(config, isolation, run_id):

        appels.append(run_id)

        # Provoquer une erreur au deuxieme essai.
        if len(appels) == 2:
            raise RuntimeError("Incident au deuxieme essai")

        # Retourner un resultat experimental fictif.
        return {
            "run_id": run_id,
            "isolation": isolation,
            "t1": "commit",
            "t2": "commit",
            "nb_commits": 2,
            "nb_aborts": 0,
            "nb_40001": 0,
            "nb_de_garde": 0,
            "invariant_ok": False,
            "lecture_non_repetable": None,
            "nb_evenements": 8,
            "historique": f"results/histories/{run_id}.jsonl"
        }

    # Remplacer la veritable experience PostgreSQL.
    monkeypatch.setattr(
        run_scenario,
        "run_experiment",
        experience_simulee
    )

    # Demander trois repetitions.
    with pytest.raises(
        RuntimeError,
        match="Incident au deuxieme essai"
    ):

        run_scenario.run_campaign(
            config={},
            scenarios=["A"],
            repetitions={"A": 3}
        )

    # Seuls les deux premiers essais ont ete appeles.
    assert len(appels) == 2

    dossier = tmp_path / "results" / "campaigns"

    # Recuperer le CSV produit.
    fichiers_csv = list(dossier.glob("*.csv"))

    assert len(fichiers_csv) == 1

    # Lire les resultats conserves.
    with fichiers_csv[0].open(
        "r", encoding="utf-8", newline=""
    ) as fichier:

        lignes = list(csv.DictReader(fichier))

    # Seul le premier essai doit apparaitre.
    assert len(lignes) == 1
    assert lignes[0]["repetition"] == "1"
    assert lignes[0]["run_id"] == appels[0]
    assert lignes[0]["nb_commits"] == "2"

    # Verifier le journal de l'incident.
    journaux = list(dossier.glob("*-errors.jsonl"))

    assert len(journaux) == 1

    incident = json.loads(
        journaux[0].read_text(encoding="utf-8")
    )

    assert incident["repetition"] == 2
    assert incident["run_id"] == appels[1]
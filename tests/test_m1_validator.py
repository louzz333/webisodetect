"""
WebIsoDetect - M1 : tests unitaires du validateur.

OBJECTIF
Vérifier que le validateur accepte les campagnes cohérentes
et rejette les incohérences couvertes par ses contrôles.

TESTS COUVERTS (9)
1. Acceptation d'une campagne valide.
2. Détection d'un historique manquant.
3. Détection d'un nombre d'événements incorrect.
4. Détection d'un nombre de commits incorrect.
5. Détection d'une issue transactionnelle incohérente.
6. Détection d'un nombre de SQLSTATE 40001 incorrect.
7. Détection d'un invariant métier incohérent.
8. Détection d'une séquence incorrecte.
9. Détection d'un identifiant expérimental dupliqué.

TECHNIQUES UTILISÉES
pytest.fixture :
    Préparer une campagne fictive valide avant chaque test.

tmp_path :
    Isoler les fichiers CSV et JSONL de chaque test.

monkeypatch.chdir :
    Modifier temporairement le répertoire courant pour
    résoudre les chemins relatifs des historiques.

pytest.mark.parametrize :
    Exécuter une même fonction de test avec plusieurs
    types d'incohérences.

pytest.raises :
    Vérifier le type et le message de l'exception attendue.

EXÉCUTION:

python -m pytest tests/test_m1_validator.py -v

LIMITES:

Les données utilisées sont synthétiques.
Aucune connexion PostgreSQL n'est nécessaire.

Ces tests vérifient les contrôles existants du validateur,
mais ne démontrent pas que toutes les incohérences possibles
sont détectées.

Les résultats expérimentaux officiels ne sont pas modifiés.
"""

import csv
import json

import pytest

from experiments.validate_campaign import validate_campaign


def ecrire_csv(chemin, lignes):
    """Ecrire une liste de dictionnaires dans un CSV."""

    with chemin.open(
        "w", encoding="utf-8", newline=""
    ) as fichier:

        writer = csv.DictWriter(
            fichier,
            fieldnames=list(lignes[0])
        )

        writer.writeheader()
        writer.writerows(lignes)


def ecrire_jsonl(chemin, events):
    """Ecrire les evenements au format JSON Lines."""

    with chemin.open("w", encoding="utf-8") as fichier:

        for event in events:

            fichier.write(
                json.dumps(event) + "\n"
            )


@pytest.fixture
def campagne_valide(tmp_path, monkeypatch):
    """Construire une campagne fictive valide du scenario D."""

    # Utiliser le dossier temporaire comme repertoire courant.
    monkeypatch.chdir(tmp_path)

    # Creer le dossier des historiques.
    dossier = tmp_path / "histories"
    dossier.mkdir()

    # Construire les chemins des fichiers temporaires.
    jsonl_path = dossier / "test-D.jsonl"
    csv_path = tmp_path / "campagne.csv"

    run_id = "TEST-D-RC"

    # Historique fictif d'une lecture non repetable.
    operations = [
        ("T1", "r", "gardes:Alami", "xid:100", True, None),
        ("T2", "w", "gardes:Alami", "xid:101", None, False),
        ("T2", "c", None, None, None, None),
        ("T1", "r", "gardes:Alami", "xid:101", False, None),
        ("T1", "c", None, None, None, None)
    ]

    events = []

    # Transformer les operations en evenements JSONL.
    for seq, operation in enumerate(operations, start=1):

        tx, op, item, version, valeur, nouvelle_valeur = operation

        events.append({
            "run_id": run_id,
            "seq": seq,
            "t": float(seq),
            "tx": tx,
            "op": op,
            "item": item,
            "version": version,
            "valeur": valeur,
            "nouvelle_valeur": nouvelle_valeur,
            "isolation": "READ COMMITTED",
            "sqlstate": None
        })

    # Construire la ligne CSV correspondant a l'historique.
    ligne = {
        "scenario": "D",
        "repetition": 1,
        "run_id": run_id,
        "isolation": "READ COMMITTED",
        "t1": "commit",
        "t2": "commit",
        "nb_commits": 2,
        "nb_aborts": 0,
        "nb_40001": 0,
        "nb_de_garde": 1,
        "invariant_ok": "True",
        "lecture_non_repetable": "True",
        "nb_evenements": 5,
        "historique": "histories/test-D.jsonl"
    }

    # Enregistrer les deux fichiers.
    ecrire_jsonl(jsonl_path, events)
    ecrire_csv(csv_path, [ligne])

    # Retourner les elements utiles aux tests.
    return csv_path, jsonl_path, ligne, events


def test_campagne_valide(campagne_valide):
    """Verifier qu'une campagne correcte est acceptee."""

    csv_path, _, _, _ = campagne_valide

    # Aucune exception ne doit etre declenchee.
    validate_campaign(csv_path)


def test_historique_manquant(campagne_valide):
    """Verifier le rejet d'un historique absent."""

    csv_path, jsonl_path, _, _ = campagne_valide

    # Supprimer uniquement le fichier temporaire.
    jsonl_path.unlink()

    with pytest.raises(
        RuntimeError,
        match="historique introuvable"
    ):
        validate_campaign(csv_path)


@pytest.mark.parametrize(
    "champ,valeur,message",
    [
        (
            "nb_evenements",
            99,
            "nombre d'evenements incorrect"
        ),
        (
            "nb_commits",
            3,
            "nombre de commits incorrect"
        ),
        (
            "t1",
            "abort (40001)",
            "issue incoherente pour T1"
        ),
        (
            "nb_40001",
            1,
            "nombre de 40001 incorrect"
        ),
        (
            "invariant_ok",
            "False",
            "invariant incoherent"
        )
    ]
)
def test_csv_incoherent(
    campagne_valide, champ, valeur, message
):
    """Verifier le rejet de differentes erreurs CSV."""

    csv_path, _, ligne, _ = campagne_valide

    # Introduire volontairement une erreur.
    ligne[champ] = valeur

    # Reecrire uniquement le CSV temporaire.
    ecrire_csv(csv_path, [ligne])

    # Verifier que le validateur detecte cette erreur.
    with pytest.raises(RuntimeError, match=message):
        validate_campaign(csv_path)


def test_sequence_incorrecte(campagne_valide):
    """Verifier le rejet d'une sequence JSONL incorrecte."""

    csv_path, jsonl_path, _, events = campagne_valide

    # Modifier volontairement le premier numero de sequence.
    events[0]["seq"] = 99

    ecrire_jsonl(jsonl_path, events)

    with pytest.raises(
        RuntimeError,
        match="sequence incorrecte"
    ):
        validate_campaign(csv_path)


def test_run_id_duplique(campagne_valide):
    """Verifier le rejet de deux essais ayant le meme Run ID."""

    csv_path, _, ligne, _ = campagne_valide

    # Ecrire deux fois le meme essai dans le CSV.
    ecrire_csv(csv_path, [ligne, ligne])

    with pytest.raises(
        RuntimeError,
        match="identifiant duplique"
    ):
        validate_campaign(csv_path)
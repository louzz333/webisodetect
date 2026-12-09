"""WebIsoDetect — validation des campagnes expérimentales M1.

# Rôle
Vérifier la cohérence des résultats CSV avec les historiques JSONL écrits par
le collecteur M3. Ce programme est en lecture seule : il ne se connecte pas à
PostgreSQL et ne modifie aucune donnée.

# Contrôles
Pour chaque essai, vérifier la présence et le nombre d'événements, l'ordre des
séquences, les identifiants et le niveau d'isolation. Comparer ensuite les
commits, abandons, issues de T1/T2, SQLSTATE 40001 et invariant métier aux
valeurs récapitulées dans le CSV.

# Limites
Le validateur contrôle la cohérence interne des fichiers produits
par le runner et le collecteur.

Il ne vérifie pas directement :
- L'état réel de la base PostgreSQL après chaque expérience.
- La reconstruction des versions MVCC à partir des écritures.
- La sérialisabilité des historiques.
- La présence de cycles dans les graphes de dépendances.
- La réalité des lectures non répétables annoncées dans le CSV.
- Le respect du nombre de répétitions initialement prévu.

La détection des anomalies transactionnelles par les graphes
de dépendances relève principalement de l'analyseur M4.

Les chemins relatifs des historiques sont résolus depuis
le répertoire courant. Le programme doit donc normalement
être exécuté depuis la racine du projet.
"""


# Analyser les arguments transmis depuis le terminal.
import argparse

# Lire les résultats expérimentaux au format CSV.
import csv

# Convertir chaque ligne JSONL en dictionnaire Python.
import json

# Compter les opérations transactionnelles et les essais
# appartenant à chaque scénario.
from collections import Counter

# Manipuler les chemins de fichiers de manière portable
# entre Windows et Linux.
from pathlib import Path

def verifier(condition, message):
    """Vérifier une condition et interrompre la campagne dès qu'elle échoue.

    Paramètres :
        condition: expression booléenne représentant un contrôle de cohérence.
        message: texte exact à transmettre si le contrôle échoue.

    Valeur de retour :
    None lorsque condition est vraie.

    Exceptions possibles :
    RuntimeError: lorsque condition est fausse; le message est conservé tel quel.
    """

    if not condition:
        raise RuntimeError(message)


def validate_campaign(csv_path):
    """Valider chaque ligne CSV en la comparant à son historique JSONL.

    Paramètres :
        csv_path: chemin pathlib.Path du CSV de campagne à contrôler.

    Valeur de retour :
    None; affiche un résultat par essai puis un bilan général.

    Exceptions possibles :
    RuntimeError:
        Campagne vide, historique manquant ou contrôle
        de cohérence non satisfait.

    OSError:
        Impossible d'ouvrir ou de lire un fichier.

    KeyError:
        Colonne CSV ou champ JSON obligatoire absent.

    ValueError:
        Valeur numérique invalide ou contenu JSON mal formé.

    Les chemins d'historique sont normalisés pour accepter les séparateurs Windows
    et Linux. Les deux transactions doivent chacune avoir exactement une issue.
    """

    # Lire le CSV comme des dictionnaires indexés par nom de colonne.
    with csv_path.open("r", encoding="utf-8", newline="") as fichier:
        resultats = list(csv.DictReader(fichier))

    # Sans ligne de données, aucun contrôle ni bilan par scénario n’est possible.
    verifier(len(resultats) > 0, "Campagne vide")

    # Détecter les doublons sur l’ensemble de la campagne.
    run_ids = set()

    # Préparer le décompte affiché à la fin de la validation.
    scenarios = Counter()

    # Valider chaque essai indépendamment avant de l’ajouter au bilan.
    for ligne in resultats:

        run_id = ligne["run_id"]

        # Un run_id identifie un essai; un doublon rend l’association CSV/JSONL ambiguë.
        verifier(
            run_id not in run_ids,
            f"{run_id} : identifiant duplique"
        )

        run_ids.add(run_id)

        # Normaliser les séparateurs pour résoudre le chemin sur le système courant.
        chemin = Path(
            ligne["historique"].replace("\\", "/")
        )

        # Le CSV ne suffit pas : chaque ligne doit pointer vers une trace réellement présente.
        verifier(
            chemin.is_file(),
            f"{run_id} : historique introuvable"
        )

        # Ignorer les lignes blanches; chaque autre ligne doit contenir un objet JSON valide.
        with chemin.open("r", encoding="utf-8") as fichier:
            events = [
                json.loads(event)
                for event in fichier
                if event.strip()
            ]

        # Comparer le nombre d’événements relus au compteur enregistré dans le CSV.
        verifier(
            len(events) == int(ligne["nb_evenements"]),
            f"{run_id} : nombre d'evenements incorrect"
        )

        # Comparer les numéros réellement enregistrés avec une
        # séquence continue allant de 1 au nombre d'événements.
        #
        # Ce contrôle détecte les numéros manquants, dupliqués
        # ou enregistrés dans un ordre incorrect.
        #
        # Il vérifie l'ordre attribué par le collecteur, mais ne
        # prouve pas l'ordre chronologique exact des opérations
        # exécutées à l'intérieur du serveur PostgreSQL.
        verifier(
            [e["seq"] for e in events]
            == list(range(1, len(events) + 1)),
            f"{run_id} : sequence incorrecte"
        )

        # all() retourne True uniquement si toutes les conditions
        # produites par l'expression sont vraies.
        #
        # Chaque événement doit appartenir au même essai.
        # Un seul identifiant différent suffit pour rejeter
        # l'association entre le CSV et l'historique JSONL.
        verifier(
            all(e["run_id"] == run_id for e in events),
            f"{run_id} : identifiant incoherent"
        )

        # Tous les événements d’un essai doivent annoncer le même niveau que le CSV.
        verifier(
            all(
                e["isolation"] == ligne["isolation"]
                for e in events
            ),
            f"{run_id} : isolation incoherente"
        )

        # Le collecteur code les validations par c et les abandons par a.
        operations = Counter(e["op"] for e in events)

        # Compter automatiquement les occurrences de chaque type
        # d'opération présent dans l'historique :
        # r = lecture, w = écriture, c = commit, a = abort.
        #
        # Counter retourne zéro lorsqu'une opération est absente.
        # Cela permet notamment de consulter operations["a"]
        # même si aucune transaction n'a été abandonnée.

        verifier(
            operations["c"] == int(ligne["nb_commits"]),
            f"{run_id} : nombre de commits incorrect"
        )

        verifier(
            operations["a"] == int(ligne["nb_aborts"]),
            f"{run_id} : nombre d'aborts incorrect"
        )

        # Contrôler séparément T1 et T2 : chacune doit avoir un seul commit ou abort.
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

        # SQLSTATE 40001 est un résultat expérimental, compté séparément des autres abandons.
        nb_40001 = sum(
            e["op"] == "a" and e["sqlstate"] == "40001"
            for e in events
        )

        verifier(
            nb_40001 == int(ligne["nb_40001"]),
            f"{run_id} : nombre de 40001 incorrect"
        )

        # Recalculer l'invariant à partir du nombre final
        # de médecins de garde déclaré dans le CSV.
        #
        # L'invariant métier exige au moins un médecin de garde.
        #
        # Attention : ce contrôle vérifie uniquement la cohérence
        # entre deux colonnes du CSV. Il ne reconstruit pas l'état
        # final de PostgreSQL à partir des opérations JSONL.
        invariant = int(ligne["nb_de_garde"]) >= 1

        verifier(
            str(invariant) == ligne["invariant_ok"],
            f"{run_id} : invariant incoherent"
        )

        # N’inclure dans le bilan que les essais qui ont passé tous les contrôles.
        scenarios[ligne["scenario"]] += 1

        print(f"[OK] {run_id}")

    # Résumer les essais validés et leur répartition par scénario.
    print("\nValidation terminee.")
    print("Essais verifies :", len(resultats))

    for scenario, nombre in sorted(scenarios.items()):
        print(f"Scenario {scenario} : {nombre} essai(s)")

    print("Tous les controles sont satisfaits.")


def main():
    """Lire le chemin CSV depuis la ligne de commande et lancer la validation.

    Valeur de retour :
    None; le bilan est affiché dans le terminal.

    Exceptions possibles :
    SystemExit: argparse signale une ligne de commande invalide.
    RuntimeError / OSError: une incohérence ou un problème de fichier est
    propagé depuis validate_campaign.
    """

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
"""
WebIsoDetect - Runner experimental M1.

Version initiale :
reproduction du Write Skew avec deux transactions concurrentes
et integration du collecteur de M3.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from getpass import getpass
from pathlib import Path

import argparse
import os
from uuid import uuid4

import csv

import psycopg

from collector.trace import Collector


# Table utilisee dans nos experiences.
TABLE = "recherche.gardes"

# Association entre les scenarios et les niveaux d'isolation.
SCENARIOS = {
    "A": "REPEATABLE READ",
    "B": "SERIALIZABLE",
    "C": "READ COMMITTED",
    "D": "READ COMMITTED"
}

ABREVIATIONS = {
    "A": "RR",
    "B": "SER",
    "C": "RC",
    "D": "RC"
}

# Parametres de connexion par defaut, sans mot de passe.
DEFAULT_DSN = (
    "host=127.0.0.1 port=5434 "
    "dbname=concurrence user=etudiant"
)

def reset_database(config):
    """Reinitialiser la table gardes de maniere atomique."""

    # Ouvrir une connexion independante.
    with psycopg.connect(**config) as conn:

        # Regrouper DELETE et INSERT dans une transaction.
        with conn.transaction():

            # Supprimer les donnees de l'experience precedente.
            conn.execute("""
                DELETE FROM recherche.gardes;
            """)

            # Recreer les deux medecins de garde.
            conn.execute("""
                INSERT INTO recherche.gardes (nom, de_garde)
                VALUES
                    ('Alami', TRUE),
                    ('Bennani', TRUE);
            """)

    print("Reinitialisation effectuee.")

def read_state(config):
    """Recuperer l'etat actuel des medecins et leurs versions."""

    with psycopg.connect(**config) as conn:

        return conn.execute("""
            SELECT nom, de_garde, xmin::text
            FROM recherche.gardes
            ORDER BY nom;
        """).fetchall()


def worker(config, col, tx, medecin, isolation, barriere):
    """Executer une transaction concurrente tracee."""

    # Indiquer si la synchronisation des lectures a reussi.
    lectures_synchronisees = False

    try:
        # Chaque thread possede sa propre connexion.
        with psycopg.connect(**config) as conn:

            # Demarrer une transaction tracee par M3.
            with col.transaction(
                conn,
                tx=tx,
                isolation=isolation
            ) as t:

                # Lire les medecins de garde.
                presents = t.read_where(
                    TABLE,
                    "nom",
                    "de_garde = %s",
                    [True],
                    colonne="de_garde"
                )

                # Verifier les conditions du scenario.
                if len(presents) != 2:
                    raise RuntimeError(
                        f"{tx} : deux medecins attendus"
                    )

                # Synchroniser les lectures.
                barriere.wait()

                lectures_synchronisees = True

                # Effectuer l'ecriture tracee.
                nb_modifiees = t.write(
                    TABLE,
                    "nom",
                    medecin,
                    "de_garde",
                    False
                )

                # Verifier le resultat de l'UPDATE.
                if nb_modifiees != 1:
                    raise RuntimeError(
                        f"{tx} : nombre de lignes incorrect"
                    )

            # La transaction a ete validee.
            return "commit"

    except psycopg.errors.SerializationFailure as e:

        # Verifier que l'abandon correspond au scenario B.
        if isolation == "SERIALIZABLE" and lectures_synchronisees:
            return f"abort ({e.sqlstate})"

        # Sinon, l'erreur est inattendue dans notre protocole.
        barriere.abort()
        raise

    except Exception:

        # Debloquer l'autre thread si necessaire.
        barriere.abort()

        # Propager l'erreur technique.
        raise


def run_experiment(config, isolation, run_id):
    """Executer une paire de transactions concurrentes."""

    chemin = Path("results/histories") / f"{run_id}.jsonl"

    # Ne pas ecraser une experience existante.
    if chemin.exists():
        raise FileExistsError(chemin)

    # Reinitialiser les donnees avant chaque experience.
    reset_database(config)

    # Verifier les conditions initiales.
    initial = read_state(config)

    print("Etat initial :", initial)

    if [(nom, garde) for nom, garde, xmin in initial] != [
        ("Alami", True),
        ("Bennani", True)
    ]:
        raise RuntimeError("Etat initial incorrect")

    # Creer les objets partages.
    col = Collector(run_id=run_id)
    barriere = threading.Barrier(2, timeout=10)

    # Executer les deux transactions dans deux threads.
    with ThreadPoolExecutor(max_workers=2) as executor:

        future1 = executor.submit(
            worker,
            config,
            col,
            "T1",
            "Alami",
            isolation,
            barriere
        )

        future2 = executor.submit(
            worker,
            config,
            col,
            "T2",
            "Bennani",
            isolation,
            barriere
        )

        # Attendre les resultats des deux transactions.
        issues = {
            "T1": future1.result(),
            "T2": future2.result()
        }

    # Observer l'etat valide apres les deux transactions.
    final = read_state(config)

    nb_de_garde = sum(
        1 for nom, garde, xmin in final if garde
    )

    invariant_ok = nb_de_garde >= 1

    # Exporter l'historique en JSONL.
    col.dump(chemin)

    print("Issues :", issues)
    print("Etat final :", final)
    print("Medecins de garde :", nb_de_garde)
    print("Invariant respecte :", invariant_ok)
    print("Nombre d'evenements :", len(col.events))
    print("Historique :", chemin)
        # Retourner les resultats pour la campagne experimentale.
    return {
        "run_id": run_id,
        "isolation": isolation,
        "t1": issues["T1"],
        "t2": issues["T2"],
        "nb_commits": sum(
            issue == "commit"
            for issue in issues.values()
        ),
        "nb_aborts": sum(
            issue.startswith("abort")
            for issue in issues.values()
        ),
        "nb_40001": sum(
            issue == "abort (40001)"
            for issue in issues.values()
        ),
        "nb_de_garde": nb_de_garde,
        "invariant_ok": invariant_ok,
        "lecture_non_repetable": None,
        "nb_evenements": len(col.events),
        "historique": chemin.as_posix()
    }

def run_experiment_d(config, run_id):
    """Reproduire une lecture non repetable en READ COMMITTED."""

    isolation = SCENARIOS["D"]

    # Construire le chemin de l'historique.
    chemin = Path("results/histories") / f"{run_id}.jsonl"

    # Proteger les anciens resultats.
    if chemin.exists():
        raise FileExistsError(chemin)

    # Reinitialiser les conditions experimentales.
    reset_database(config)

    initial = read_state(config)

    print("Etat initial :", initial)

    # Verifier que les deux medecins sont de garde.
    if [(nom, garde) for nom, garde, xmin in initial] != [
        ("Alami", True),
        ("Bennani", True)
    ]:
        raise RuntimeError("Etat initial incorrect")

    # Creer un collecteur commun aux deux transactions.
    col = Collector(run_id=run_id)

    # Ouvrir deux connexions independantes.
    with psycopg.connect(**config) as conn1:
        with psycopg.connect(**config) as conn2:

            # Ouvrir la transaction de lecture T1.
            with col.transaction(
                conn1,
                tx="T1",
                isolation=isolation
            ) as t1:

                # Premiere lecture d'Alami par T1.
                premiere_lecture = t1.read_where(
                    TABLE,
                    "nom",
                    "nom = %s",
                    ["Alami"],
                    colonne="de_garde"
                )

                print("T1 premiere lecture :", premiere_lecture)

                # Ouvrir T2 pendant que T1 reste active.
                with col.transaction(
                    conn2,
                    tx="T2",
                    isolation=isolation
                ) as t2:

                    # T2 modifie Alami.
                    nb_modifiees = t2.write(
                        TABLE,
                        "nom",
                        "Alami",
                        "de_garde",
                        False
                    )

                    # Verifier que l'ecriture a reussi.
                    if nb_modifiees != 1:
                        raise RuntimeError(
                            "T2 : nombre de lignes incorrect"
                        )

                # La sortie du bloc T2 provoque son COMMIT.
                print("T2 : commit")

                # T1 est toujours dans la meme transaction.
                # Elle effectue une seconde lecture d'Alami.
                seconde_lecture = t1.read_where(
                    TABLE,
                    "nom",
                    "nom = %s",
                    ["Alami"],
                    colonne="de_garde"
                )

                print("T1 seconde lecture :", seconde_lecture)

            # La sortie du bloc T1 provoque son COMMIT.
            print("T1 : commit")

    # Recuperer l'etat final valide.
    final = read_state(config)

    # Verifier que les deux lectures concernent bien une ligne.
    if len(premiere_lecture) != 1 or len(seconde_lecture) != 1:
        raise RuntimeError("Nombre de lignes lues incorrect")

    # Comparer les resultats des deux lectures.
    lecture_non_repetable = (
        premiere_lecture != seconde_lecture
    )

    # Compter les medecins encore de garde.
    nb_de_garde = sum(
        1 for nom, garde, xmin in final if garde
    )

    invariant_ok = nb_de_garde >= 1

    # Enregistrer l'historique experimental.
    col.dump(chemin)

    # Afficher les resultats.
    print("Issues :", {"T1": "commit", "T2": "commit"})
    print("Etat final :", final)
    print("Lecture non repetable :", lecture_non_repetable)
    print("Medecins de garde :", nb_de_garde)
    print("Invariant respecte :", invariant_ok)
    print("Nombre d'evenements :", len(col.events))
    print("Historique :", chemin) # Retourner les resultats de l'experience D.
    return {
        "run_id": run_id,
        "isolation": isolation,
        "t1": "commit",
        "t2": "commit",
        "nb_commits": 2,
        "nb_aborts": 0,
        "nb_40001": 0,
        "nb_de_garde": nb_de_garde,
        "invariant_ok": invariant_ok,
        "lecture_non_repetable": lecture_non_repetable,
        "nb_evenements": len(col.events),
        "historique": chemin.as_posix()
    }

def parse_args():
    """Recuperer les arguments transmis depuis le terminal."""

    parser = argparse.ArgumentParser(
        description="WebIsoDetect - Runner experimental M1"
    )

    parser.add_argument(
        "--scenario",
        choices=["ALL"] + list(SCENARIOS),
        default="ALL",
        help="Scenario a executer (defaut : ALL)"
    )

    parser.add_argument(
        "--repetitions",
        type=int,
        default=None,
        help="Nombre de repetitions"
    )

    parser.add_argument(
        "--dsn",
        default=os.getenv("WEBISODETECT_DSN", DEFAULT_DSN),
        help="Parametres de connexion PostgreSQL"
    )

    parser.add_argument(
        "--ask-password",
        action="store_true",
        help="Demander le mot de passe PostgreSQL"
    )

    args = parser.parse_args()

    # Refuser un nombre de repetitions invalide.
    if args.repetitions is not None:
        if args.repetitions < 1:
            parser.error(
                "--repetitions doit etre superieur ou egal a 1"
            )

    return args

def generate_run_id(scenario):
    """Generer un identifiant pour chaque experience."""

    # Generer un identifiant aleatoire.
    identifiant = uuid4().hex[:12]

    # Recuperer l'abreviation du niveau d'isolation.
    abreviation = ABREVIATIONS[scenario]

    return f"M1-{scenario}-{abreviation}-{identifiant}"


def run_campaign(config, scenarios, repetitions):
    """Executer une campagne et enregistrer les resultats."""

    # Generer un identifiant propre a cette campagne.
    campaign_id = f"M1-campaign-{uuid4().hex[:12]}"

    # Creer le dossier des resultats experimentaux.
    dossier = Path("results/campaigns")
    dossier.mkdir(parents=True, exist_ok=True)

    # Construire le chemin du fichier CSV.
    csv_path = dossier / f"{campaign_id}.csv"

    # Definir les colonnes du tableau.
    colonnes = [
        "scenario",
        "repetition",
        "run_id",
        "isolation",
        "t1",
        "t2",
        "nb_commits",
        "nb_aborts",
        "nb_40001",
        "nb_de_garde",
        "invariant_ok",
        "lecture_non_repetable",
        "nb_evenements",
        "historique"
    ]

    # Calculer le nombre total d'essais.
    total = sum(repetitions.values())

    # Compteur des essais termines.
    compteur = 0

    print("Campagne :", campaign_id)
    print("Nombre total d'essais :", total)
    print("Fichier CSV :", csv_path)

    # Ouvrir un nouveau fichier sans ecraser les anciens.
    with csv_path.open(
        "x",
        encoding="utf-8",
        newline=""
    ) as fichier:

        # Creer le gestionnaire CSV.
        writer = csv.DictWriter(
            fichier,
            fieldnames=colonnes
        )

        # Ecrire les noms des colonnes.
        writer.writeheader()

        # Parcourir les scenarios.
        for scenario in scenarios:

            # Parcourir les repetitions du scenario.
            for numero in range(
                1, repetitions[scenario] + 1
            ):

                # Generer un identifiant unique pour cet essai.
                run_id = generate_run_id(scenario)

                print("\n" + "=" * 60)

                print(
                    f"Essai {compteur + 1}/{total} "
                    f"- Scenario {scenario} "
                    f"- Repetition {numero}"
                )

                print("Run ID :", run_id)

                # Selectionner le protocole experimental.
                if scenario == "D":

                    resultat = run_experiment_d(
                        config,
                        run_id=run_id
                    )

                else:

                    resultat = run_experiment(
                        config,
                        isolation=SCENARIOS[scenario],
                        run_id=run_id
                    )

                # Ajouter les informations de la campagne.
                ligne = {
                    "scenario": scenario,
                    "repetition": numero,
                    **resultat
                }

                # Enregistrer les resultats de cet essai.
                writer.writerow(ligne)

                # Vider le tampon d'ecriture Python.
                fichier.flush()

                # Incrementer le compteur.
                compteur += 1

    print("\n" + "=" * 60)
    print("Campagne terminee.")
    print("Essais termines :", compteur, "/", total)
    print("Resultats CSV :", csv_path)


def main():

    # Recuperer les arguments.
    args = parse_args()

    # Preparer la configuration PostgreSQL.
    config = {
        "conninfo": args.dsn,
        "connect_timeout": 5,
        "autocommit": True,
        "options": (
            "-c statement_timeout=10000 "
            "-c lock_timeout=5000"
        )
    }

    # Demander le mot de passe si necessaire.
    if args.ask_password:

        password = getpass("Mot de passe PostgreSQL : ")

        if not password:
            raise SystemExit(
                "Erreur : mot de passe vide."
            )

        config["password"] = password

    # Configurer la campagne complete.
    if args.scenario == "ALL":

        scenarios = ["A", "B", "C", "D"]

        nombre = (
            args.repetitions
            if args.repetitions is not None
            else 20
        )

        repetitions = {
            "A": nombre,
            "B": nombre,
            "C": nombre,
            "D": 1
        }

    # Configurer un seul scenario.
    else:

        scenarios = [args.scenario]

        nombre = (
            args.repetitions
            if args.repetitions is not None
            else 1
        )

        repetitions = {
            args.scenario: nombre
        }

    # Executer la campagne.
    run_campaign(
        config,
        scenarios,
        repetitions
    )


if __name__ == "__main__":
    main()
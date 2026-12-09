"""WebIsoDetect — M1 : PostgreSQL et expériences de concurrence.

# Objectif
Automatiser la reproduction d'anomalies d'isolation et produire des historiques
utilisables par l'analyseur de dépendances. Le collecteur développé par M3 trace
les lectures, écritures et transactions.

# Scénarios et invariant
A — REPEATABLE READ : reproduire le Write Skew.
B — SERIALIZABLE : prévenir le Write Skew par SSI de PostgreSQL.
C — READ COMMITTED : reproduire le Write Skew.
D — READ COMMITTED : observer une lecture non répétable.
Invariant métier : au moins un médecin doit rester de garde.

A, B et C synchronisent les lectures avant les écritures. D impose cet ordre :
T1 lit, T2 modifie et valide, puis T1 relit. Aucun retry après SQLSTATE 40001 :
cet abandon est un résultat expérimental; une erreur technique interrompt la
campagne.

# Environnement
PostgreSQL 16, Python 3.12 et Psycopg 3.

# Utilisation
Campagne complète :
    python -m experiments.run_scenario
Scénario individuel :
    python -m experiments.run_scenario --scenario B
Répétitions personnalisées :
    python -m experiments.run_scenario --scenario A --repetitions 5
Authentification interactive :
    python -m experiments.run_scenario --scenario B --ask-password

# Résultats
Les historiques JSONL sont enregistrés dans results/histories/; les CSV de
campagne et journaux d'incidents sont enregistrés dans results/campaigns/.

# Limites
Les campagnes doivent être exécutées successivement, car les essais partagent
la table recherche.gardes. Une erreur technique interrompt la campagne. Les
traces partielles ne sont pas toujours conservées et les résultats sont propres
à ce protocole expérimental.
"""
# Synchronisation des transactions concurrentes.
import threading

# Execution de fonctions dans plusieurs threads et
# recuperation de leurs resultats ou exceptions.
from concurrent.futures import ThreadPoolExecutor

# Saisie du mot de passe sans affichage dans le terminal.
from getpass import getpass

# Manipulation portable des chemins Windows et Linux.
from pathlib import Path

# Analyse des arguments transmis en ligne de commande.
import argparse

# Lecture des variables d'environnement, notamment le DSN.
import os

# Generation d'identifiants aleatoires pour les experiences.
from uuid import uuid4

# Serialisation des incidents techniques au format JSON.
import json

# Horodatage des incidents en temps universel UTC.
from datetime import datetime, timezone

# Lecture et ecriture de fichiers CSV.
import csv

# Pilote Python permettant de communiquer avec PostgreSQL.
import psycopg

# Collecteur developpe par M3 pour tracer les lectures,
# les ecritures, les commits et les abandons.
from collector.trace import Collector

# Table utilisée dans nos expériences.
TABLE = "recherche.gardes"
# Association entre les scénarios et les niveaux d’isolation.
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
# Paramètres de connexion par défaut, sans mot de passe.
DEFAULT_DSN = (
    "host=127.0.0.1 port=5434 "
    "dbname=concurrence user=etudiant"
)

def reset_database(config):
    """Rétablir les deux lignes de départ avant un essai.

    Paramètres :
        config: paramètres transmis à psycopg.connect.

    Valeur de retour :
    None; affiche une confirmation après le commit.

    Exceptions possibles :
    psycopg.Error: si la connexion ou la transaction SQL échoue.

    DELETE et INSERT sont regroupés dans une transaction afin qu’un échec ne laisse pas la table à moitié réinitialisée."""
    # Ouvrir une connexion indépendante.
    with psycopg.connect(**config) as conn:
        # Regrouper DELETE et INSERT dans une transaction.
        with conn.transaction():
            # Supprimer les données de l’expérience précédente.
            conn.execute("""

                DELETE FROM recherche.gardes;

            """)
            # Recréer les deux médecins de garde.
            conn.execute("""

                INSERT INTO recherche.gardes (nom, de_garde)

                VALUES

                    ('Alami', TRUE),

                    ('Bennani', TRUE);

            """)
    print("Reinitialisation effectuee.")

def read_state(config):
    """Lire l’état des gardes et la version PostgreSQL de chaque ligne.

    Paramètres :
        config: paramètres transmis à psycopg.connect.

    Valeur de retour :
    Lignes (nom, de_garde, xmin::text), triées par nom.

    Exceptions possibles :
    psycopg.Error: si la connexion ou la requête échoue.

    xmin est une observation MVCC; le protocole ne s’en sert pas pour décider du résultat."""
    with psycopg.connect(**config) as conn:
        return conn.execute("""

            SELECT nom, de_garde, xmin::text

            FROM recherche.gardes

            ORDER BY nom;

        """).fetchall()

def worker(config, col, tx, medecin, isolation, barriere):
    """Exécuter une transaction de l’essai A, B ou C dans son thread.

    Paramètres :
        config: paramètres de connexion.
        col: collecteur M3 partagé.
        tx: identifiant T1 ou T2.
        medecin: médecin dont la garde est désactivée.
        isolation: niveau PostgreSQL du scénario.
        barriere: synchronisation des deux lectures.

    Valeur de retour :
    "commit" ou "abort (SQLSTATE)" pour un abandon sérialisable attendu.

    Exceptions possibles :
    Exception: propage les erreurs techniques et abandons inattendus après avoir libéré l’autre thread.

    Chaque thread ouvre sa propre connexion. La barrière impose que les deux lectures précèdent les écritures."""
    # Suivre si les deux lectures ont atteint le point de synchronisation.
    lectures_synchronisees = False
    try:
        # Chaque thread possède sa propre connexion PostgreSQL.
        with psycopg.connect(**config) as conn:
            # Démarrer une transaction tracée par M3.
            with col.transaction(
                conn,
                tx=tx,
                isolation=isolation
            ) as t:
                # Lire les médecins de garde visibles par cette transaction.
                presents = t.read_where(
                    TABLE,
                    "nom",
                    "de_garde = %s",
                    [True],
                    colonne="de_garde"
                )
                # Vérifier que l’état initial attendu est présent.
                if len(presents) != 2:
                    raise RuntimeError(
                        f"{tx} : deux medecins attendus"
                    )
                # La barrière garantit que les deux transactions ont lu avant les écritures.
                # Sans elle, l’ordonnancement pourrait changer le phénomène observé.
                barriere.wait()
                lectures_synchronisees = True
                # Effectuer l’écriture tracée de la transaction.
                nb_modifiees = t.write(
                    TABLE,
                    "nom",
                    medecin,
                    "de_garde",
                    False
                )
                # Vérifier que l’UPDATE a touché exactement une ligne.
                if nb_modifiees != 1:
                    raise RuntimeError(
                        f"{tx} : nombre de lignes incorrect"
                    )
            # La sortie normale du contexte valide la transaction.
            return "commit"
    except psycopg.errors.SerializationFailure as e:
        # Ne traiter comme résultat expérimental que l’abandon attendu en B.
        # SSI surveille les antidependances lecture-ecriture
        # afin de detecter des structures dangereuses susceptibles
        # de produire une execution non serialisable.
        #
        # PostgreSQL peut alors abandonner une transaction
        # avec le SQLSTATE 40001.
        #
        # Cet abandon constitue un resultat experimental attendu
        # dans le scenario B et non une panne technique.

        if isolation == "SERIALIZABLE" and lectures_synchronisees:
            return f"abort ({e.sqlstate})"
        # Un abandon à un autre niveau révèle une erreur inattendue.
        barriere.abort()
        raise
    except Exception:
        # Rompre la barrière pour libérer l’autre thread en cas d’erreur.
        barriere.abort()
        # Laisser remonter l’erreur technique à la campagne.
        raise

def run_experiment(config, isolation, run_id):
    """Lancer un essai A, B ou C, puis enregistrer son état et son historique.

    Paramètres :
        config: paramètres de connexion.
        isolation: niveau d’isolation.
        run_id: identifiant unique de l’historique JSONL.

    Valeur de retour :
    Dictionnaire des issues, compteurs, invariant et chemin.

    Exceptions possibles :
    FileExistsError: si un historique du même nom existe.
    Exception: propage les erreurs de base de données ou d’écriture.

    Sous SERIALIZABLE, SSI (Serializable Snapshot Isolation) peut annuler une transaction afin d’empêcher le Write Skew."""
    chemin = Path("results/histories") / f"{run_id}.jsonl"
    # Ne jamais écraser un historique déjà produit.
    if chemin.exists():
        raise FileExistsError(chemin)
    # Réinitialiser les données avant chaque essai indépendant.
    reset_database(config)
    # Confirmer les deux gardes actives avant l’essai.
    initial = read_state(config)
    print("Etat initial :", initial)
    if [(nom, garde) for nom, garde, xmin in initial] != [
        ("Alami", True),
        ("Bennani", True)
    ]:
        raise RuntimeError("Etat initial incorrect")
    # Créer le collecteur et la synchronisation partagés par les threads.
    col = Collector(run_id=run_id)
    # Le délai libère la campagne si un thread échoue avant la synchronisation.
    barriere = threading.Barrier(2, timeout=10)
    # Exécuter les deux transactions dans des threads distincts.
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
        # Récupérer les résultats; result() propage aussi les erreurs des threads.
        issues = {
            "T1": future1.result(),
            "T2": future2.result()
        }
    # Observer l’état validé après les deux transactions.
    final = read_state(config)
    nb_de_garde = sum(
        1 for nom, garde, xmin in final if garde
    )
    invariant_ok = nb_de_garde >= 1
    # Écrire l’historique du collecteur au format JSONL.
    col.dump(chemin)
    print("Issues :", issues)
    print("Etat final :", final)
    print("Medecins de garde :", nb_de_garde)
    print("Invariant respecte :", invariant_ok)
    print("Nombre d'evenements :", len(col.events))
    print("Historique :", chemin)  # Retourner les resultats pour la campagne experimentale.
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
    """Exécuter le scénario D avec deux transactions READ COMMITTED.

    Paramètres :
        config: paramètres de connexion.
        run_id: identifiant unique de l’historique JSONL.

    Valeur de retour :
    Dictionnaire des issues, comparaison des lectures et compteurs.

    Exceptions possibles :
    FileExistsError: si l’historique existe déjà.
    Exception: propage toute erreur technique ou incohérence de lignes.

    READ COMMITTED prend un nouvel instantané à chaque instruction; la seconde lecture de T1 peut voir la valeur validée par T2."""
    isolation = SCENARIOS["D"]
    # Construire le chemin de l’historique de l’essai.
    chemin = Path("results/histories") / f"{run_id}.jsonl"
    # Protéger les historiques déjà produits.
    if chemin.exists():
        raise FileExistsError(chemin)
    # Reinitialiser les conditions experimentales.
    reset_database(config)
    initial = read_state(config)
    print("Etat initial :", initial)  # Verifier que les deux medecins sont de garde.
    if [(nom, garde) for nom, garde, xmin in initial] != [
        ("Alami", True),
        ("Bennani", True)
    ]:
        raise RuntimeError("Etat initial incorrect")
    # Créer un collecteur commun pour relier les événements de T1 et T2.
    col = Collector(run_id=run_id)
    # Ouvrir deux connexions indépendantes pour les transactions.
    with psycopg.connect(**config) as conn1:
        with psycopg.connect(**config) as conn2:
            # Ouvrir T1 et conserver son contexte actif pendant l’essai de T2.
            with col.transaction(
                conn1,
                tx="T1",
                isolation=isolation
            ) as t1:
                # Première lecture d’Alami par T1.
                premiere_lecture = t1.read_where(
                    TABLE,
                    "nom",
                    "nom = %s",
                    ["Alami"],
                    colonne="de_garde"
                )
                print("T1 premiere lecture :", premiere_lecture)  # Ouvrir T2 pendant que T1 reste active.
                with col.transaction(
                    conn2,
                    tx="T2",
                    isolation=isolation
                ) as t2:
                    # T2 désactive la garde d’Alami.
                    nb_modifiees = t2.write(
                        TABLE,
                        "nom",
                        "Alami",
                        "de_garde",
                        False
                    )
                    # Vérifier que l’écriture a modifié une ligne.
                    if nb_modifiees != 1:
                        raise RuntimeError(
                            "T2 : nombre de lignes incorrect"
                        )
                # La sortie normale du bloc T2 provoque son COMMIT.
                print("T2 : commit")  # T1 reste dans la même transaction pendant cette lecture.
                # T1 effectue une seconde lecture d’Alami.
                seconde_lecture = t1.read_where(
                    TABLE,
                    "nom",
                    "nom = %s",
                    ["Alami"],
                    colonne="de_garde"
                )
                print("T1 seconde lecture :", seconde_lecture)  # La sortie normale du bloc T1 provoque son COMMIT.
            print("T1 : commit")  # Récupérer l’état final validé.
    final = read_state(config)
    # Vérifier que chaque lecture a renvoyé exactement une ligne.
    if len(premiere_lecture) != 1 or len(seconde_lecture) != 1:
        raise RuntimeError("Nombre de lignes lues incorrect")
    # Comparer les valeurs observées par T1.
    lecture_non_repetable = (
        premiere_lecture != seconde_lecture
    )
    # Compter les médecins encore de garde.
    nb_de_garde = sum(
        1 for nom, garde, xmin in final if garde
    )
    invariant_ok = nb_de_garde >= 1
    # Enregistrer l’historique expérimental.
    col.dump(chemin)
    # Afficher les résultats de la lecture non répétable.
    print("Issues :", {"T1": "commit", "T2": "commit"})
    print("Etat final :", final)
    print("Lecture non repetable :", lecture_non_repetable)
    print("Medecins de garde :", nb_de_garde)
    print("Invariant respecte :", invariant_ok)
    print("Nombre d'evenements :", len(col.events))
    print("Historique :", chemin)  # Retourner le résultat de l’expérience D.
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
    """Définir et valider les options de ligne de commande.

    Valeur de retour :
    argparse.Namespace avec scenario, repetitions, dsn et ask_password.

    Exceptions possibles :
    SystemExit: argparse termine le programme si un argument est invalide.

    Les valeurs par défaut et messages d’aide sont préservés."""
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
    # Refuser un nombre de répétitions inférieur à un.
    if args.repetitions is not None:
        if args.repetitions < 1:
            parser.error(
                "--repetitions doit etre superieur ou egal a 1"
            )
    return args

def generate_run_id(scenario):
    """Créer un identifiant lisible et pratiquement unique.

    Paramètres :
        scenario: code A, B, C ou D.

    Valeur de retour :
    Identifiant M1 contenant scénario, abréviation et suffixe aléatoire.

    Exceptions possibles :
    KeyError: si scenario ne figure pas dans ABREVIATIONS."""
    # Générer le suffixe aléatoire de l’identifiant.
    identifiant = uuid4().hex[:12]
    # Récupérer l’abréviation du niveau d’isolation.
    abreviation = ABREVIATIONS[scenario]
    return f"M1-{scenario}-{abreviation}-{identifiant}"

def enregistrer_erreur(
    dossier,
    campaign_id,
    scenario,
    repetition,
    run_id,
    erreur
):
    """Ajouter un incident technique au journal JSONL de la campagne.

    Paramètres :
        dossier: répertoire de sortie.
        campaign_id: identifiant de campagne.
        scenario: code du scénario.
        repetition: numéro de répétition à partir de 1.
        run_id: identifiant de l’essai en échec.
        erreur: exception dont le type et le SQLSTATE éventuel seront consignés.

    Valeur de retour :
    None; ajoute une ligne sans effacer les précédentes.

    Exceptions possibles :
    OSError: si le journal ne peut pas être écrit.

    Un incident technique est séparé des abandons SQL 40001."""
    # Construire le chemin du journal d’incidents.
    chemin = dossier / f"{campaign_id}-errors.jsonl"
    # Construire les informations utiles au diagnostic.
    evenement = {
        "date": datetime.now(timezone.utc).isoformat(),
        "campaign_id": campaign_id,
        "scenario": scenario,
        "repetition": repetition,
        "run_id": run_id,
        "type_erreur": type(erreur).__name__,
        "sqlstate": getattr(erreur, "sqlstate", None)
    }
    # Ajouter l’incident sans écraser les précédents.
    with chemin.open("a", encoding="utf-8") as fichier:
        fichier.write(
            json.dumps(evenement, ensure_ascii=False) + "\n"
        )
    print("Incident technique enregistre :", chemin)

def run_campaign(config, scenarios, repetitions):
    """Exécuter les essais et écrire une ligne CSV après chaque succès.

    Paramètres :
        config: paramètres de connexion.
        scenarios: codes des scénarios dans l’ordre fourni.
        repetitions: nombre d’essais par scénario.

    Valeur de retour :
    None; affiche un bilan et conserve les résultats dans le CSV.

    Exceptions possibles :
    Exception: propage l’erreur après journalisation de l’incident.
    OSError ou csv.Error: si les fichiers de sortie sont inaccessibles.

    Le mode exclusif "x" évite d’écraser un ancien CSV. flush() conserve les lignes déjà écrites."""
    # Générer un identifiant propre à cette campagne.
    campaign_id = f"M1-campaign-{uuid4().hex[:12]}"
    # Créer le dossier des résultats expérimentaux.
    dossier = Path("results/campaigns")
    dossier.mkdir(parents=True, exist_ok=True)
    # Construire le chemin du fichier CSV.
    csv_path = dossier / f"{campaign_id}.csv"
    # Définir les colonnes du tableau de résultats.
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
    # Calculer le nombre total d’essais planifiés.
    total = sum(repetitions.values())
    # Compteur des essais terminés.
    compteur = 0
    print("Campagne :", campaign_id)
    print("Nombre total d'essais :", total)
    print("Fichier CSV :", csv_path)  # Créer un nouveau fichier sans écraser les précédents.
    # Le mode exclusif « x » empêche de remplacer un ancien résultat.
    with csv_path.open(
        "x",
        encoding="utf-8",
        newline=""
    ) as fichier:
        # Créer l’écrivain CSV avec l’ordre de colonnes attendu.
        writer = csv.DictWriter(
            fichier,
            fieldnames=colonnes
        )
        # Écrire l’en-tête du CSV.
        writer.writeheader()
        # Parcourir les scénarios dans l’ordre demandé.
        for scenario in scenarios:
            # Parcourir les répétitions du scénario.
            for numero in range(
                1, repetitions[scenario] + 1
            ):
                # Générer un identifiant unique pour cet essai.
                run_id = generate_run_id(scenario)
                print("\n" + "=" * 60)
                print(
                    f"Essai {compteur + 1}/{total} "
                    f"- Scenario {scenario} "
                    f"- Repetition {numero}"
                )
                print("Run ID :", run_id)  # Sélectionner le protocole expérimental du scénario.
                try:
                    # Sélectionner le protocole expérimental du scénario.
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
                except Exception as erreur:
                    # Conserver une trace distincte de l’incident technique.
                    enregistrer_erreur(
                        dossier=dossier,
                        campaign_id=campaign_id,
                        scenario=scenario,
                        repetition=numero,
                        run_id=run_id,
                        erreur=erreur
                    )
                    # Propager l’erreur afin d’interrompre la campagne.
                    raise
                # Ajouter les informations de campagne à la ligne.
                ligne = {
                    "scenario": scenario,
                    "repetition": numero,
                    **resultat
                }
                # Enregistrer les résultats de cet essai.
                writer.writerow(ligne)
                # Vider le tampon Python pour préserver les lignes précédentes.
                # Sauvegarder chaque ligne avant l’essai suivant.
                # Transmettre les donnees du tampon Python

                # au systeme d'exploitation apres chaque essai.
                #
                # Cela limite la perte de resultats en cas
                # d'interruption normale du programme.
                #
                # Attention : flush() ne garantit pas a lui seul
                # la persistance physique des donnees sur le disque.

                fichier.flush()
                # Incrémenter le compteur des essais terminés.
                compteur += 1
    print("\n" + "=" * 60)
    print("Campagne terminee.")
    print("Essais termines :", compteur, "/", total)
    print("Resultats CSV :", csv_path)

def main():
    """Assembler la configuration et lancer la campagne demandée.

    Valeur de retour :
    None; les résultats sont écrits dans les fichiers de campagne.

    Exceptions possibles :
    SystemExit: en cas d’erreur PostgreSQL, de collision ou d’interruption.

    Les valeurs de connexion, délais, répétitions et messages du runner sont préservés.
    """
    # Récupérer les arguments validés par argparse.
    args = parse_args()
    # Préparer la configuration PostgreSQL et ses délais.
    config = {
    # Chaine contenant les parametres de connexion PostgreSQL.
    "conninfo": args.dsn,

    # Temps maximal de connexion : 5 secondes.
    "connect_timeout": 5,

    # Eviter les transactions implicites de Psycopg.
    # Les transactions experimentales sont ouvertes explicitement
    # par le collecteur.
    "autocommit": True,

    # Limites temporelles cote serveur PostgreSQL.
    # Les valeurs sont exprimees en millisecondes.
    "options": (
        "-c statement_timeout=10000 "
        "-c lock_timeout=5000"
    )
    }
    # Demander le mot de passe uniquement si l’option a été fournie.
    if args.ask_password:
        password = getpass("Mot de passe PostgreSQL : ")
        if not password:
            raise SystemExit(
                "Erreur : mot de passe vide."
            )
        config["password"] = password
    # Configurer les répétitions de la campagne complète.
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
    # Configurer le scénario demandé.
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
    # Exécuter la campagne et convertir les erreurs prévues en messages CLI.
    try:
        run_campaign(
            config,
            scenarios,
            repetitions
        )
    except psycopg.OperationalError as erreur:
        # Erreur liée à la connexion ou au fonctionnement de PostgreSQL.
        raise SystemExit(
            f"Erreur operationnelle PostgreSQL : {erreur}"
        ) from erreur
    except FileExistsError as erreur:
        # Un fichier existe déjà : ne jamais écraser les résultats.
        raise SystemExit(
            f"Collision de fichier : {erreur}"
        ) from erreur
    except KeyboardInterrupt:
        # L’utilisateur a interrompu volontairement la campagne.
        raise SystemExit(
            "\nCampagne interrompue par l'utilisateur."
        )
if __name__ == "__main__":
    main()

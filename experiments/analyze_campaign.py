"""WebIsoDetect — analyse statistique des campagnes M1.

# Rôle
Lire un CSV de campagne après validation, calculer les indicateurs par
scénario et produire une synthèse CSV ainsi que des graphiques comparatifs.
L'analyse ne nécessite aucune connexion à PostgreSQL.

# Interprétation
Les taux transactionnels utilisent le nombre de commits et d'abandons comme
dénominateur. Les violations et essais avec abandon sont calculés par essai.
Le scénario D, dont le protocole mesure les lectures non répétables, est exclu
des graphiques comparant les scénarios A, B et C.

# Fichiers produits
Une synthèse CSV et deux images PNG sont écrites dans un nouveau sous-dossier
de results/analysis portant le nom du fichier CSV analysé.

# Utilisation
Exécuter depuis la racine du projet :

    python -m experiments.analyze_campaign CHEMIN_DU_CSV

Le programme valide d'abord la campagne, calcule les indicateurs,
puis génère les fichiers de synthèse.

# Principes méthodologiques
- Chaque scénario est analysé indépendamment.
- Les résultats sont calculés uniquement sur les essais enregistrés.
- Les incidents techniques ne sont pas comptabilisés comme
  des abandons transactionnels.
- Les taux sont exprimés en pourcentage et arrondis à deux décimales.
- Une mesure non réalisée est distinguée d'une mesure égale à zéro.
- Les résultats expérimentaux bruts ne sont jamais modifiés.

# Limites
Les statistiques sont descriptives et propres au protocole étudié.
Elles ne permettent pas de généraliser les taux observés à toutes
les applications PostgreSQL.

Aucun intervalle de confiance ni test statistique d'hypothèse
n'est calculé.

L'analyse repose sur les informations enregistrées dans le CSV
et sur les contrôles effectués par validate_campaign.

Le programme suppose que les essais d'un même scénario utilisent
le même niveau d'isolation.

La campagne officielle comporte 20 essais pour chacun des
scénarios A, B et C, mais un seul essai pour D.

Une campagne interrompue peut être analysée si ses résultats
enregistrés satisfont les contrôles du validateur. Cela ne signifie
pas que toutes les répétitions prévues ont été exécutées.
"""

# Analyser les arguments transmis depuis le terminal.
import argparse

# Lire les résultats expérimentaux et exporter leur synthèse.
import csv

# Regrouper automatiquement les essais par scénario.
from collections import defaultdict

# Manipuler les chemins de fichiers indépendamment
# du système d'exploitation utilisé.
from pathlib import Path

# Construire, personnaliser et enregistrer les graphiques.
import matplotlib.pyplot as plt

# Vérifier la cohérence des données avant leur analyse.
# Cette fonction ne nécessite aucune connexion PostgreSQL.
from experiments.validate_campaign import validate_campaign

def calculer_statistiques(resultats):
    """Calculer les compteurs et taux pour chaque scénario présent.

    Paramètres :
        resultats: lignes du CSV sous forme de dictionnaires de chaînes.

    Valeur de retour :
    Liste de dictionnaires, un par scénario, dans l’ordre alphabétique.

    Exceptions possibles :
    KeyError / ValueError: champ absent ou valeur numérique invalide.
    ZeroDivisionError: un groupe ne contient aucune transaction terminée.

    Les taux de commits et d’abandons portent sur les transactions. Le taux de
    violations et celui des essais avec abandon portent sur les essais. Les
    lectures non répétables valent None lorsqu’un scénario ne fournit pas cette
    mesure.
    """

    # Construire un groupe de lignes pour chaque code de scénario.
    # Créer un dictionnaire dont chaque nouvelle clé
    # reçoit automatiquement une liste vide.
    #
    # defaultdict(list) évite de vérifier manuellement
    # si le scénario existe déjà dans le dictionnaire.
    groupes = defaultdict(list)

    # Ajouter chaque ligne CSV au groupe correspondant.
    for ligne in resultats:
        groupes[ligne["scenario"]].append(ligne)

    # Cette liste contiendra une seule ligne de synthèse
    # pour chaque scénario analysé.
    synthese = []

    # Calculer les indicateurs sans mélanger les protocoles expérimentaux.
    for scenario, lignes in sorted(groupes.items()):

        nb_essais = len(lignes)

        # Additionner les validations enregistrées pour le scénario.
        commits = sum(
            int(l["nb_commits"]) for l in lignes
        )

        # Additionner tous les abandons transactionnels, y compris ceux hors 40001.
        aborts = sum(
            int(l["nb_aborts"]) for l in lignes
        )

        nb_transactions = commits + aborts

        # Isoler les SQLSTATE 40001, résultat attendu possible sous SERIALIZABLE.
        nb_40001 = sum(
            int(l["nb_40001"]) for l in lignes
        )

        # Cet indicateur compte les essais touchés, pas le nombre de transactions annulées.
        # En Python, True vaut 1 et False vaut 0 dans un calcul.
        #
        # sum() permet donc de compter les essais contenant
        # au moins un abandon transactionnel.
        #
        # Un essai contenant deux abandons serait compté une
        # seule fois par cet indicateur.
        essais_avec_abandon = sum(
            int(l["nb_aborts"]) > 0 for l in lignes
        )

        # Une violation est déterminée par la valeur booléenne écrite dans le CSV.
        violations = sum(
            l["invariant_ok"] == "False"
            for l in lignes
        )

        # Répartir les issues entre T1 et T2 pour repérer une asymétrie.
        # Compter séparément les abandons de T1 et T2.
        #
        # Ce comptage permet d'observer si les abandons
        # sont répartis entre les deux transactions.
        #
        # Une différence observée ne démontre pas à elle seule
        # l'existence d'un biais systématique de PostgreSQL.
        # L'ordonnancement des threads peut varier entre les essais.
        aborts_t1 = sum(
            l["t1"].startswith("abort")
            for l in lignes
        )

        aborts_t2 = sum(
            l["t2"].startswith("abort")
            for l in lignes
        )

        # Moyenne calculée sur les essais du scénario, et non sur les transactions.
        moyenne_gardes = sum(
            int(l["nb_de_garde"]) for l in lignes
        ) / nb_essais

        # Totaliser les événements de trace pour documenter le volume observé.
        nb_evenements = sum(
            int(l["nb_evenements"]) for l in lignes
        )

        # Une cellule vide signifie que la campagne n’a pas mesuré cette propriété.
        # Lors de la lecture d'un CSV, une valeur absente
        # est représentée par une chaîne vide.
        #
        # Sélectionner uniquement les essais dans lesquels
        # la lecture non répétable a effectivement été mesurée.
        #
        # Une cellule vide ne doit pas être interprétée
        # comme une absence d'anomalie.
        lectures_testees = [
            l for l in lignes
            if l["lecture_non_repetable"] != ""
        ]

        lectures_non_repetables = sum(
            l["lecture_non_repetable"] == "True"
            for l in lectures_testees
        )

        # Rassembler les valeurs calculées dans une ligne exportable en CSV.
        # FORMULES STATISTIQUES
        #
        # Taux de commit :
        #     nombre de commits / nombre de transactions * 100
        #
        # Taux d'abandon :
        #     nombre d'abandons / nombre de transactions * 100
        #
        # Taux d'essais avec abandon :
        #     nombre d'essais avec abandon / nombre d'essais * 100
        #
        # Taux de violation :
        #     nombre d'essais avec invariant violé / nombre d'essais * 100
        #
        # Moyenne des médecins de garde :
        #     somme des nombres finaux de gardes / nombre d'essais
        #
        # Les taux transactionnels et les taux expérimentaux
        # ne possèdent pas nécessairement le même dénominateur.
        #
        # round(valeur, 2) arrondit les résultats exportés
        # à deux décimales pour faciliter leur lecture.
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
            # Retourner None si aucun essai n'a mesuré cette anomalie.
            # Retourner 0 si elle a été recherchée mais jamais observée.
            # Retourner un entier positif si elle a été observée.
            "lectures_non_repetables": (
                lectures_non_repetables
                if lectures_testees else None
            )
        })

    return synthese


def exporter_synthese(synthese, dossier):
    """Écrire la synthèse dans synthese.csv sans écraser un fichier existant.

    Paramètres :
        synthese: lignes de synthèse retournées par calculer_statistiques.
        dossier: répertoire de sortie déjà créé.

    Valeur de retour :
    None; affiche le chemin du CSV créé.

    Exceptions possibles :
    FileExistsError: si synthese.csv existe déjà.
    OSError / csv.Error: si le fichier ne peut pas être créé ou écrit.

    Les noms de colonnes sont pris dans les clés du premier élément de synthese.
    """

    # Construire le chemin du fichier de synthèse.
    chemin = dossier / "synthese.csv"

    # Le mode "x" crée exclusivement un nouveau fichier.
    # Si le fichier existe déjà, FileExistsError est levée.
    #
    # UTF-8 permet de conserver les caractères accentués.
    # newline="" laisse le module csv gérer les fins de ligne
    # et évite notamment les lignes vides supplémentaires
    # sous Windows.
    with chemin.open(
        "x", encoding="utf-8", newline=""
    ) as fichier:

        # Récupérer automatiquement les noms des colonnes
        # depuis les clés du premier dictionnaire.
        #
        # La synthèse doit contenir au moins une ligne.
        writer = csv.DictWriter(
            fichier,
            fieldnames=list(synthese[0])
        )

        # Écrire les noms des colonnes.
        writer.writeheader()

        # Écrire toutes les lignes statistiques.
        # Chaque dictionnaire correspond à un scénario.
        writer.writerows(synthese)

    print("Synthese CSV :", chemin)


def generer_graphiques(synthese, dossier):
    """Créer les graphiques PNG des issues et violations pour A, B et C.

    Paramètres :
        synthese: lignes de synthèse calculées pour la campagne.
        dossier: répertoire où enregistrer les deux images.

    Valeur de retour :
    None; ne crée aucun graphique si aucun scénario A, B ou C n’est présent.

    Exceptions possibles :
    OSError / matplotlib exceptions: si une image ne peut pas être produite.

    Le graphique des issues empile les pourcentages de commits et d’abandons.
    Le scénario D est écarté car il suit un protocole différent.
    """

    # D mesure une lecture non répétable; il n’est pas comparable aux essais A, B et C.
    # Conserver uniquement les scénarios A, B et C.
    #
    # Ces trois scénarios étudient le Write Skew
    # à différents niveaux d'isolation.
    #
    # D étudie une autre anomalie, la lecture non répétable,
    # selon un entrelacement différent des transactions.
    #
    # Son inclusion dans ces graphiques pourrait conduire
    # à une comparaison méthodologiquement trompeuse.
    donnees = [
        l for l in synthese
        if l["scenario"] in ("A", "B", "C")
    ]

    # Ne produire aucun graphique comparatif si la campagne
    # contient uniquement le scénario D.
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

    # Première figure : taux de commits et abandons, empilés à 100 %.

    # Créer une figure de 9 pouces de largeur
    # et 5 pouces de hauteur.
    #
    # fig représente le conteneur global de l'image.
    # ax représente la zone dans laquelle sont dessinées
    # les barres, les axes, les annotations et les légendes.
    fig, ax = plt.subplots(figsize=(9, 5))

    # Dessiner d'abord les taux de commits.
    barres_commits = ax.bar(
        labels, commits, label="Commit"
    )

    # Dessiner ensuite les taux d'abandons.
    #
    # bottom=commits indique que chaque barre d'abandons
    # commence au sommet de la barre de commits.
    #
    # Les deux catégories forment ainsi une barre empilée
    # représentant environ 100 % des transactions,
    # sous réserve des arrondis.
    barres_aborts = ax.bar(
        labels, aborts, bottom=commits, label="Abort"
    )

    # Ajouter les pourcentages directement dans les barres.
    #
    # :.0f affiche la valeur sans chiffre après la virgule.
    # Cette mise en forme concerne seulement les annotations
    # du graphique et ne modifie pas les statistiques du CSV.
    #
    # if v else "" évite d'afficher une annotation pour
    # une portion de barre égale à zéro.
    #
    # label_type="center" centre le texte dans chaque portion.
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


    # Ajuster la disposition pour limiter les chevauchements
    # entre les titres, les axes et les annotations.
    fig.tight_layout()

    # Enregistrer l'image au format PNG avec une résolution
    # de 300 points par pouce.
    #
    # bbox_inches="tight" réduit les marges autour du contenu.

    fig.savefig(
        dossier / "issues_transactions.png",
        dpi=300,
        bbox_inches="tight"
    )

    # Fermer la figure après son enregistrement.
    # Cela évite de conserver inutilement des figures
    # en mémoire lorsque plusieurs analyses sont exécutées.
    plt.close(fig)

    # Seconde figure : fréquence des essais où l’invariant métier est violé.
    # Créer une figure de 9 pouces de largeur
    # et 5 pouces de hauteur.
    #
    # fig représente le conteneur global de l'image.
    # ax représente la zone dans laquelle sont dessinées
    # les barres, les axes, les annotations et les légendes.
    fig, ax = plt.subplots(figsize=(9, 5))

    barres = ax.bar(labels, violations)

    # Afficher le taux de violation au-dessus de chaque barre.
    #
    # Contrairement au graphique empilé, afficher aussi 0 %,
    # car l'absence de violation constitue un résultat important.
    #
    # padding=4 ajoute un espacement de quatre points
    # entre la barre et son annotation.
    ax.bar_label(
        barres,
        labels=[f"{v:.0f} %" for v in violations],
        padding=4
    )

    ax.set_title("Taux de violation de l'invariant métier")
    ax.set_ylabel("Pourcentage des essais")
    ax.set_ylim(0, 115)

    # Ajuster la disposition pour limiter les chevauchements
    # entre les titres, les axes et les annotations.
    fig.tight_layout()

    # Enregistrer l'image au format PNG avec une résolution
    # de 300 points par pouce.
    #
    # bbox_inches="tight" réduit les marges autour du contenu.

    fig.savefig(
        dossier / "violations_invariant.png",
        dpi=300,
        bbox_inches="tight"
    )

    # Fermer la figure après son enregistrement.
    # Cela évite de conserver inutilement des figures
    # en mémoire lorsque plusieurs analyses sont exécutées.
    plt.close(fig)

    print("Graphiques enregistres dans :", dossier)


def main():
    """Valider les entrées, calculer les statistiques et produire les sorties.

    Valeur de retour :
    None; affiche la synthèse principale dans le terminal.

    Exceptions possibles :
    SystemExit: argparse signale une ligne de commande invalide.
    RuntimeError / OSError / ValueError: validation, lecture ou analyse
    impossible; l’erreur est propagée à l’appelant.
    FileExistsError: le dossier d’analyse de cette campagne existe déjà.
    """

    # Lire le chemin d’entrée fourni par l’utilisateur.
    parser = argparse.ArgumentParser(
        description="Analyse statistique des campagnes M1"
    )

    parser.add_argument("csv_path", type=Path)

    args = parser.parse_args()

    # Vérifier la cohérence des résultats CSV et JSONL
    # avant de produire des statistiques.
    #
    # Si une incohérence est détectée, le validateur lève
    # une exception et l'analyse est interrompue.
    #
    # Cette validation ne constitue cependant pas une preuve
    # indépendante de sérialisabilité des historiques.
    validate_campaign(args.csv_path)

    # Charger les mêmes lignes CSV après validation.
    with args.csv_path.open(
        "r", encoding="utf-8", newline=""
    ) as fichier:

        resultats = list(csv.DictReader(fichier))

    # Transformer les résultats bruts en une ligne par scénario.
    synthese = calculer_statistiques(resultats)

    ## Path.stem retourne le nom du fichier sans son extension.
    #
    # Exemple :
    # M1-campaign-45c844e5a773.csv
    # devient M1-campaign-45c844e5a773.
    #
    # Chaque campagne possède ainsi son propre dossier d'analyse.
    dossier = (
        Path("results/analysis")
        / args.csv_path.stem
    )

    # parents=True crée les dossiers parents manquants.
    #
    # exist_ok=False refuse la création si le dossier existe.
    # Cela protège les analyses précédemment produites.
    #
    # En cas d'échec pendant un export, le dossier peut
    # toutefois contenir des résultats partiels.
    dossier.mkdir(parents=True, exist_ok=False)

    exporter_synthese(synthese, dossier)

    generer_graphiques(synthese, dossier)

    # Afficher un résumé compact qui reprend les indicateurs centraux.
    print("\n=== SYNTHESE EXPERIMENTALE ===")

    for ligne in synthese:

        print(
            f'Scenario {ligne["scenario"]} : '
            f'{ligne["nb_essais"]} essais | '
            f'{ligne["nb_commits"]} commits | '
            f'{ligne["nb_aborts"]} abandons | '
            f'{ligne["taux_violation_pct"]} % de violations'
        )

# Exécuter main() uniquement lorsque ce module est lancé
# directement comme programme Python.
#
# Lors d'une importation depuis Pytest ou un autre module,
# les fonctions sont disponibles sans lancer l'analyse.
if __name__ == "__main__":
    main()
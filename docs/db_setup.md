# Configuration PostgreSQL et expériences de concurrence

**Projet :** WebIsoDetect
**Responsabilité :** M1 - PostgreSQL et expériences de concurrence

## 1. Objectif

Cette documentation présente la configuration de l'environnement PostgreSQL, l'initialisation des données expérimentales, l'exécution des scénarios de concurrence et la validation des résultats.

L'objectif est de garantir la reproductibilité des expériences tout en préservant les structures initialement fournies par l'enseignant.

## 2. Environnement technique

| Composant | Configuration utilisée |
|---|---|
| SGBD | PostgreSQL 16.15 |
| Conteneur Docker | `tp_conc_pg` |
| Base de données | `concurrence` |
| Utilisateur PostgreSQL | `etudiant` |
| Adresse locale | `127.0.0.1` |
| Port externe | `5434` |
| Port interne Docker | `5432` |
| Schéma expérimental | `recherche` |
| Python | 3.12.16 |
| Pilote PostgreSQL | Psycopg 3 |
| Tests automatisés | Pytest |
| Visualisation | Matplotlib |

Les paramètres correspondent à l'environnement utilisé pour la campagne expérimentale officielle.

## 3. Organisation des fichiers

| Fichier ou dossier | Description |
|---|---|
| `sql/00_recherche.sql` | Initialisation du schéma et de la table expérimentale |
| `sql/reset_recherche.sql` | Réinitialisation des données |
| `experiments/run_scenario.py` | Runner des expériences A, B, C et D |
| `experiments/validate_campaign.py` | Validation des résultats CSV et JSONL |
| `experiments/analyze_campaign.py` | Analyse statistique et graphiques |
| `results/manual/` | Traces des expériences manuelles |
| `results/histories/` | Historiques transactionnels JSONL |
| `results/campaigns/` | Résultats des campagnes CSV |
| `results/analysis/` | Synthèses statistiques et graphiques |
| `tests/test_m1_runner.py` | Tests du runner |
| `tests/test_m1_validator.py` | Tests du validateur |
| `tests/test_m1_analysis.py` | Tests de l'analyse statistique |

## 4. Préparation de l'environnement Python

Depuis la racine du dépôt, créer et activer un environnement Conda si nécessaire :

    conda create -n webisodetect python=3.12 -y
    conda activate webisodetect
    python -m pip install -r requirements.txt

Vérifier les dépendances installées :

    python -m pip check

## 5. Démarrage de PostgreSQL

Vérifier la présence du conteneur fourni par l'enseignant :

    docker ps -a

Démarrer le conteneur s'il est arrêté :

    docker start tp_conc_pg

Vérifier la version du serveur :

    docker exec tp_conc_pg psql -U etudiant -d concurrence -c "SELECT version();"

Il n'est pas nécessaire de supprimer ou de recréer le volume Docker existant.

## 6. Authentification

La chaîne de connexion utilisée par défaut est :

    host=127.0.0.1 port=5434 dbname=concurrence user=etudiant

Aucun mot de passe n'est inscrit dans le runner M1.

Pour une authentification interactive, utiliser l'option `--ask-password`.

Pour une exécution non interactive, notamment lors de l'intégration collective, il est possible de configurer le fichier PostgreSQL `pgpass.conf`.

Sous Windows, son emplacement standard est :

    %APPDATA%\postgresql\pgpass.conf

Format de la ligne de configuration :

    127.0.0.1:5434:concurrence:etudiant:MOT_DE_PASSE

Remplacer le dernier champ par le mot de passe réel de l'environnement local.

Ce fichier ne doit jamais être ajouté au dépôt Git.

Le runner accepte également un DSN personnalisé via l'option `--dsn` ou la variable d'environnement `WEBISODETECT_DSN`.

## 7. Initialisation de la base expérimentale

Les expériences utilisent le schéma `recherche` afin de distinguer les tables du projet des tables pédagogiques présentes dans le schéma `public`.

Depuis Miniconda Prompt sous Windows, exécuter :

    docker exec -i tp_conc_pg psql -U etudiant -d concurrence -v ON_ERROR_STOP=1 < sql\00_recherche.sql

La table `recherche.gardes` contient deux colonnes :

| Colonne | Type | Description |
|---|---|---|
| `nom` | TEXT PRIMARY KEY | Identifiant unique du médecin |
| `de_garde` | BOOLEAN NOT NULL | État de garde |

L'invariant métier exige qu'au moins un médecin reste de garde.

Cet invariant n'est volontairement pas imposé par une contrainte SQL interligne, afin de permettre l'observation des anomalies étudiées.

## 8. Réinitialisation des données

Avant une expérience manuelle, exécuter :

    docker exec -i tp_conc_pg psql -U etudiant -d concurrence -v ON_ERROR_STOP=1 < sql\reset_recherche.sql

État initial attendu :

| Médecin | De garde |
|---|---|
| Alami | TRUE |
| Bennani | TRUE |

Le nombre initial de médecins de garde doit être égal à deux.

Le runner automatisé effectue lui-même cette réinitialisation avant chaque essai.

## 9. Scénarios expérimentaux

| Scénario | Isolation | Phénomène étudié |
|---|---|---|
| A | REPEATABLE READ | Write Skew |
| B | SERIALIZABLE | Prévention du Write Skew par SSI |
| C | READ COMMITTED | Write Skew |
| D | READ COMMITTED | Lecture non répétable |

Les scénarios A, B et C utilisent deux connexions indépendantes et deux threads synchronisés par une barrière.

Le scénario D utilise deux transactions dont l'entrelacement est contrôlé explicitement.

Aucun retry automatique n'est effectué après un abandon SQLSTATE 40001, car cet abandon constitue un résultat expérimental.

## 10. Exécution des expériences

Exécuter un seul essai du scénario A :

    python -m experiments.run_scenario --scenario A --ask-password

Exécuter cinq essais du scénario B :

    python -m experiments.run_scenario --scenario B --repetitions 5 --ask-password

Exécuter la campagne complète :

    python -m experiments.run_scenario --ask-password

La configuration par défaut comporte 20 essais pour A, 20 pour B, 20 pour C et un pour D, soit 61 essais.

Les campagnes doivent être exécutées successivement et non simultanément, car elles partagent la même table expérimentale.

Chaque nouvelle campagne produit ses propres identifiants et fichiers de résultats.

## 11. Campagne officielle

La campagne de référence est conservée dans :

`results/campaigns/M1-campaign-45c844e5a773.csv`

| Scénario | Essais | Commits | Abandons 40001 | Violations de l'invariant |
|---|---:|---:|---:|---:|
| A | 20 | 40 | 0 | 20 |
| B | 20 | 20 | 20 | 0 |
| C | 20 | 40 | 0 | 20 |
| D | 1 | 2 | 0 | 0 |
| Total | 61 | 102 | 20 | 40 |

Une lecture non répétable a également été observée dans le scénario D.

Ces résultats caractérisent le protocole étudié et ne doivent pas être généralisés à l'ensemble des charges de travail PostgreSQL.

## 12. Validation des résultats

Depuis la racine du projet :

    python -m experiments.validate_campaign results/campaigns/M1-campaign-45c844e5a773.csv

Le validateur contrôle notamment les identifiants, les séquences des événements, les issues transactionnelles et la cohérence des compteurs.

La campagne officielle contient 61 historiques validés et 485 événements collectés.

Cette validation ne reconstruit pas indépendamment l'état final de PostgreSQL et ne constitue pas une preuve de sérialisabilité.

## 13. Analyse statistique

Pour analyser une nouvelle campagne :

    python -m experiments.analyze_campaign CHEMIN_DU_CSV

Le programme produit :

- `synthese.csv`
- `issues_transactions.png`
- `violations_invariant.png`

Les résultats sont enregistrés dans un nouveau sous-dossier de `results/analysis/`.

L'analyse officielle est déjà disponible dans :

`results/analysis/M1-campaign-45c844e5a773/`

Le programme refuse de recréer un dossier d'analyse existant afin de protéger les résultats précédents.

## 14. Tests automatisés

Exécuter les tests M1 :

    python -m pytest tests/test_m1_runner.py tests/test_m1_validator.py tests/test_m1_analysis.py -q

La suite comporte 30 tests :

- 13 tests du runner ;
- 9 tests du validateur ;
- 8 tests de l'analyse statistique.

Ces tests ne nécessitent aucune connexion à PostgreSQL et utilisent notamment des données synthétiques, des fonctions simulées et des fichiers temporaires.

## 15. Intégration avec les autres composants

Le runner utilise le collecteur développé par M3 afin d'enregistrer les opérations transactionnelles.

L'adaptateur `adapters/history.py` permet de convertir les identifiants de versions PostgreSQL en identifiants logiques de transactions.

Les historiques normalisés sont destinés à l'analyseur de dépendances développé par M4.

Le runner peut être lancé sans argument et accepte un DSN personnalisé afin de faciliter son intégration avec le programme développé par M5.

L'exécution complète de la chaîne d'intégration reste à confirmer collectivement.

## 16. Limites et précautions

- Ne pas modifier les tables pédagogiques du schéma `public`.
- Ne pas supprimer le volume Docker pour réinitialiser une expérience.
- Ne pas exécuter plusieurs campagnes simultanément.
- Ne jamais publier les mots de passe.
- Distinguer les abandons SQLSTATE 40001 des incidents techniques.
- Conserver les résultats de la campagne officielle.
- Ne pas considérer les séquences du collecteur comme une mesure exacte de l'ordre interne des opérations du serveur.
- Les traces partielles d'une expérience interrompue ne sont pas systématiquement conservées.
- Les tests logiciels complètent les expériences PostgreSQL, mais ne les remplacent pas.
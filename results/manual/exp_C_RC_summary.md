# Expérience C : reproduction du Write Skew sous READ COMMITTED

## 1. Environnement

- Date : 06/12/2026
- SGBD : PostgreSQL 16.15
- Base de données : concurrence
- Table : recherche.gardes
- Niveau d'isolation : READ COMMITTED
- Nombre de transactions concurrentes : 2
- Réessai automatique : non

## 2. Objectif

Vérifier si le niveau d'isolation READ COMMITTED permet l'apparition du Write Skew dans le scénario des médecins de garde.

Cette expérience complète les expériences A et B afin de comparer le comportement des trois niveaux d'isolation PostgreSQL étudiés dans WebIsoDetect.

## 3. Invariant métier

Au moins un médecin doit rester de garde après la validation des transactions.

Un médecin peut quitter sa garde uniquement si le nombre de médecins de garde observé est strictement supérieur à 1.

## 4. Protocole expérimental

1. Réinitialisation de la table recherche.gardes.
2. Ouverture de deux transactions en READ COMMITTED.
3. Lecture des deux médecins par T1 et T2.
4. Comptage des médecins de garde par chaque transaction.
5. Modification de la ligne Alami par T1.
6. Modification de la ligne Bennani par T2.
7. Validation des deux transactions.
8. Vérification des versions finales.
9. Vérification de l'invariant métier.

Le protocole est identique à celui des expériences A et B, à l'exception du niveau d'isolation.

## 5. Résultats expérimentaux

| Indicateur | Résultat |
|---|---|
| Nombre initial de médecins de garde | 2 |
| Nombre observé par T1 | 2 |
| Nombre observé par T2 | 2 |
| xmin initial | 851 |
| XID de T1 | 852 |
| XID de T2 | 853 |
| UPDATE de T1 | Réussi |
| UPDATE de T2 | Réussi |
| COMMIT de T1 | Réussi |
| COMMIT de T2 | Réussi |
| Transactions validées | 2 |
| Transactions abandonnées | 0 |
| Erreurs SQLSTATE 40001 | 0 |
| État final d'Alami | FALSE |
| État final de Bennani | FALSE |
| Nombre final de médecins de garde | 0 |
| Invariant respecté | Non |
| Write Skew observé | Oui |

## 6. Analyse des versions MVCC

### Versions initiales

| nom | de_garde | xmin |
|---|---|---|
| Alami | TRUE | 851 |
| Bennani | TRUE | 851 |

### Versions produites par les transactions

| Transaction | nom | de_garde | xmin | Statut |
|---|---|---|---|---|
| T1 | Alami | FALSE | 852 | Validée |
| T2 | Bennani | FALSE | 853 | Validée |

### État final observé

| nom | de_garde | xmin | xmax | ctid |
|---|---|---|---|---|
| Alami | FALSE | 852 | 0 | (0,30) |
| Bennani | FALSE | 853 | 0 | (0,31) |

Les deux transactions ont observé les versions créées par la transaction 851 avant de produire chacune une nouvelle version d'une ligne différente.

Les deux nouvelles versions ont été validées.

## 7. Analyse du graphe de dépendances

| Source | Destination | Type | Item |
|---|---|---|---|
| T1 | T2 | RW | Bennani |
| T2 | T1 | RW | Alami |

Représentation du graphe :

    T1 -- RW(Bennani) --> T2
    T2 -- RW(Alami) ----> T1

Les deux anti-dépendances RW forment un cycle.

Aucun conflit WW n'existe entre T1 et T2, puisque les écritures concernent deux lignes distinctes.

Les deux transactions étant validées, le cycle démontre la non-sérialisabilité de l'exécution observée.

## 8. Interprétation

Le niveau READ COMMITTED fournit un nouvel instantané pour chaque instruction SQL ordinaire.

Cependant, les deux transactions ont vérifié le nombre de médecins de garde avant d'effectuer leurs modifications respectives.

Les instructions UPDATE ne réévaluent pas la règle métier utilisée lors de la lecture précédente.

Chaque transaction a donc pris une décision individuellement correcte à partir des données observées, mais la combinaison des deux décisions a conduit à la violation de l'invariant global.

## 9. Comparaison des expériences A, B et C

| Indicateur | A : RR | B : SERIALIZABLE | C : RC |
|---|---|---|---|
| Transactions lancées | 2 | 2 | 2 |
| Transactions validées | 2 | 1 | 2 |
| Transactions abandonnées | 0 | 1 | 0 |
| Erreurs 40001 | 0 | 1 | 0 |
| Conflits WW | 0 | 0 | 0 |
| Médecins de garde à la fin | 0 | 1 | 0 |
| Invariant respecté | Non | Oui | Non |
| Write Skew observé | Oui | Non | Oui |

## 10. Conclusion

Le Write Skew a été reproduit avec succès sous READ COMMITTED.

Les résultats montrent que READ COMMITTED et REPEATABLE READ peuvent permettre une violation de l'invariant métier dans le scénario étudié.

En revanche, SERIALIZABLE a empêché cette anomalie lors de l'expérience B en provoquant un échec de sérialisation.

Ces observations confirment les hypothèses expérimentales pour les essais manuels réalisés.

Les répétitions automatisées permettront d'étudier la fréquence des anomalies et des abandons dans les conditions expérimentales retenues.

Les sorties des sessions sont conservées séparément. Le graphe présenté est déduit manuellement des opérations et des versions observées, et non produit automatiquement par le collecteur.

## 11. Fichiers associés

- exp_C_RC_S1.txt
- exp_C_RC_S2.txt
- exp_C_RC_summary.md

## 12. Documentation technique

- PostgreSQL 16 : Transaction Isolation
  https://www.postgresql.org/docs/16/transaction-iso.html

- PostgreSQL 16 : System Columns
  https://www.postgresql.org/docs/16/ddl-system-columns.html
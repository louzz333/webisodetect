# Expérience B : prévention du Write Skew sous SERIALIZABLE

## 1. Environnement

- Date : 06/12/2026
- SGBD : PostgreSQL 16.15
- Base de données : concurrence
- Table : recherche.gardes
- Niveau d'isolation : SERIALIZABLE
- Nombre de transactions concurrentes : 2
- Mécanisme de contrôle de concurrence : MVCC et SSI
- Réessai automatique : non

## 2. Objectif

Vérifier si le niveau d'isolation SERIALIZABLE de PostgreSQL permet d'empêcher le Write Skew précédemment reproduit sous REPEATABLE READ lors de l'expérience A.

Le protocole expérimental reste identique à celui de l'expérience A. Seul le niveau d'isolation est modifié afin d'évaluer son influence sur la préservation de l'invariant métier.

## 3. Invariant métier

Au moins un médecin doit rester de garde après la validation des transactions.

Un médecin est autorisé à quitter sa garde uniquement si le nombre de médecins de garde observé est strictement supérieur à 1.

## 4. Protocole expérimental

1. Réinitialisation de la table recherche.gardes.
2. Ouverture de deux transactions en SERIALIZABLE.
3. Lecture de l'état initial par les deux transactions.
4. Vérification du nombre de médecins de garde.
5. Modification de la ligne Alami par T1.
6. Modification de la ligne Bennani par T2.
7. Tentative de validation de T1.
8. Tentative de validation de T2.
9. Vérification de l'état final et de l'invariant métier.
10. Vérification du statut des transactions avec pg_xact_status().

## 5. Résultats expérimentaux

| Indicateur | Résultat |
|---|---|
| Nombre initial de médecins de garde | 2 |
| Nombre observé par T1 | 2 |
| Nombre observé par T2 | 2 |
| xmin initial | 846 |
| XID de T1 | 847 |
| XID de T2 | 848 |
| UPDATE de T1 | Réussi |
| UPDATE de T2 | Réussi |
| COMMIT de T1 | Réussi |
| COMMIT de T2 | Échec |
| Transactions validées | 1 |
| Transactions abandonnées | 1 |
| Code SQLSTATE | 40001 |
| État final d'Alami | FALSE |
| État final de Bennani | TRUE |
| Nombre final de médecins de garde | 1 |
| Invariant respecté | Oui |
| Write Skew dans l'état validé | Non |

## 6. Message d'erreur observé

La transaction T2 a rencontré l'erreur suivante lors de sa tentative de validation :

```
ERROR:  40001: could not serialize access due to read/write dependencies among transactions
DETAIL:  Reason code: Canceled on identification as a pivot, during commit attempt.
HINT:  The transaction might succeed if retried.
LOCATION:  PreCommit_CheckForSerializationFailure, predicate.c:4662
```

Le code SQLSTATE 40001 correspond à un échec de sérialisation.

PostgreSQL a identifié T2 comme une transaction pivot dans une structure dangereuse de dépendances et a refusé sa validation afin de préserver la sérialisabilité.

## 7. Analyse des versions MVCC

### Versions initiales

| nom | de_garde | xmin |
|---|---|---|
| Alami | TRUE | 846 |
| Bennani | TRUE | 846 |

### Versions produites par les UPDATE

| Transaction | nom | de_garde | xmin | Statut final |
|---|---|---|---|---|
| T1 | Alami | FALSE | 847 | committed |
| T2 | Bennani | FALSE | 848 | aborted |

### État final réellement observé

| nom | de_garde | xmin | xmax | ctid |
|---|---|---|---|---|
| Alami | FALSE | 847 | 0 | (0,23) |
| Bennani | TRUE | 846 | 848 | (0,22) |

La ligne Bennani conserve sa valeur initiale TRUE malgré la présence de xmax = 848.

Cette observation s'explique par l'abandon de la transaction 848. PostgreSQL tient compte du statut des transactions pour déterminer la visibilité des versions.

Un xmax non nul ne signifie donc pas nécessairement qu'une version est devenue invisible.

## 8. Vérification du statut des transactions

La requête suivante a été exécutée :

```sql
SELECT
    pg_xact_status('846'::xid8) AS reset,
    pg_xact_status('847'::xid8) AS alami,
    pg_xact_status('848'::xid8) AS bennani;
```

Résultat réellement obtenu :

| reset | alami | bennani |
|---|---|---|
| committed | committed | aborted |

Cette vérification confirme que la modification de T2 n'a pas été validée, malgré le succès de son instruction UPDATE.

## 9. Analyse du graphe de dépendances

Les deux transactions ont lu les mêmes lignes avant de modifier chacune une ligne différente.

Les dépendances entre les transactions concurrentes sont les suivantes :

| Source | Destination | Type | Item |
|---|---|---|---|
| T1 | T2 | RW | Bennani |
| T2 | T1 | RW | Alami |

Le graphe potentiel avant l'abandon est représenté par :

```
T1 -- RW(Bennani) --> T2
T2 -- RW(Alami) ----> T1
```

Deux anti-dépendances RW forment un cycle potentiel.

Aucun conflit WW n'existe entre T1 et T2, car les deux transactions modifient des lignes différentes, même si elles écrivent dans la même colonne de_garde.

Le mécanisme SSI de PostgreSQL détecte une structure dangereuse et provoque l'abandon de T2.

Le graphe final limité aux transactions validées de l'expérience contient uniquement T1. Il ne comporte donc aucun cycle entre ces transactions.

## 10. Comparaison avec l'expérience A

| Indicateur | A : REPEATABLE READ | B : SERIALIZABLE |
|---|---|---|
| Transactions lancées | 2 | 2 |
| Transactions validées | 2 | 1 |
| Transactions abandonnées | 0 | 1 |
| Erreurs 40001 | 0 | 1 |
| Conflits WW | 0 | 0 |
| Médecins de garde à la fin | 0 | 1 |
| Invariant respecté | Non | Oui |
| Write Skew dans l'état validé | Oui | Non |

## 11. Interprétation

Contrairement à REPEATABLE READ, SERIALIZABLE ajoute au mécanisme d'isolation par instantané une surveillance des dépendances susceptibles de provoquer des anomalies de sérialisation.

Dans cette expérience, les deux transactions ont effectué leurs modifications avec succès. Cependant, PostgreSQL a refusé la validation de T2 afin d'empêcher une exécution non sérialisable.

Cette expérience montre également que le succès d'une instruction UPDATE ne garantit pas le succès de la transaction entière.

Le collecteur d'historiques de WebIsoDetect devra donc enregistrer les versions lues et écrites, les validations, les abandons et les codes SQLSTATE associés.

## 12. Conclusion

Le niveau d'isolation SERIALIZABLE a permis d'empêcher le Write Skew dans le scénario étudié.

L'abandon de la transaction T2 avec le code SQLSTATE 40001 a préservé l'invariant métier en garantissant qu'au moins un médecin reste de garde.

L'hypothèse expérimentale est confirmée pour cette exécution manuelle.

Les répétitions automatisées permettront ultérieurement d'évaluer la fréquence des abandons et la préservation de l'invariant dans les conditions expérimentales retenues.

Les sorties des deux sessions constituent des preuves expérimentales manuelles. Elles ne constituent pas encore un historique global horodaté produit par le collecteur.

## 13. Fichiers associés

- exp_B_SER_S1.txt
- exp_B_SER_S2.txt
- exp_B_SER_summary.md

## 14. Documentation technique

- PostgreSQL 16 : Transaction Isolation  
  https://www.postgresql.org/docs/16/transaction-iso.html

- PostgreSQL 16 : System Columns  
  https://www.postgresql.org/docs/16/ddl-system-columns.html

- PostgreSQL 16 : System Information Functions  
  https://www.postgresql.org/docs/16/functions-info.html
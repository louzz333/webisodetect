# Expérience D : reproduction d'une lecture non répétable sous READ COMMITTED

## 1. Environnement

- SGBD : PostgreSQL 16.15
- Base de données : concurrence
- Schéma : recherche
- Table : recherche.gardes
- Niveau d'isolation : READ COMMITTED
- Nombre de transactions concurrentes : 2
- Anomalie étudiée : Non-repeatable Read
- Réessai automatique : non

## 2. Objectif

Vérifier qu'une transaction exécutée sous READ COMMITTED peut observer deux valeurs différentes d'une même donnée lorsque celle-ci est modifiée et validée par une transaction concurrente.

Cette expérience complète les expériences A, B et C en étudiant une anomalie produisant un cycle constitué de dépendances RW et WR.

Elle permet également d'étudier la distinction entre la violation d'un invariant métier et la présence d'une anomalie d'isolation.

## 3. Choix de conception

Une première version de cette expérience a été réalisée sur la table pédagogique recherche.demo_concurrence.

Afin de simplifier l'architecture du projet, de faciliter son intégration et de garantir une structure commune aux quatre expériences, la table recherche.gardes a finalement été retenue.

Ce choix permet de réutiliser les scripts SQL existants sans introduire une table supplémentaire dans les scénarios officiels du projet.

## 4. Invariant métier

Au moins un médecin doit rester de garde après la validation des transactions.

Le départ d'Alami est autorisé uniquement lorsque le nombre de médecins de garde observé est supérieur à 1.

Contrairement aux expériences A et C, l'objectif de cette expérience n'est pas de provoquer une violation de cet invariant.

## 5. État initial

Les deux médecins sont initialement de garde.

| nom | de_garde | xmin | ctid |
|---|---|---|---|
| Alami | TRUE | 856 | (0,32) |
| Bennani | TRUE | 856 | (0,33) |

## 6. Protocole expérimental

1. Réinitialisation de la table recherche.gardes.
2. Ouverture de T1 en READ COMMITTED.
3. Première lecture de la ligne Alami par T1.
4. Ouverture de T2 en READ COMMITTED.
5. Vérification du nombre de médecins de garde par T2.
6. Modification de l'état de garde d'Alami par T2.
7. Exécution d'un deuxième UPDATE identique par T2.
8. Validation de T2.
9. Deuxième lecture de la ligne Alami par T1.
10. Validation de T1.
11. Vérification de l'état final et de l'invariant métier.

Les deux UPDATE successifs constituent un écart par rapport au protocole initialement prévu, qui ne comportait qu'une seule modification. Cet écart ne remet pas en cause l'observation de la lecture non répétable.

Dans cette expérience, T1 joue le rôle de lecteur et T2 celui d'écrivain, indépendamment des noms utilisés dans les invites des sessions psql.

## 7. Résultats expérimentaux

| Indicateur | Résultat |
|---|---|
| Première lecture de T1 | TRUE |
| Nombre de médecins observé par T2 | 2 |
| Valeur écrite par T2 | FALSE |
| Nombre d'UPDATE exécutés | 2 |
| Deuxième lecture de T1 | FALSE |
| xmin de la première lecture | 856 |
| xmin de la deuxième lecture | 858 |
| XID de T2 | 858 |
| COMMIT de T1 | Réussi |
| COMMIT de T2 | Réussi |
| Transactions validées | 2 |
| Transactions abandonnées | 0 |
| Nombre final de médecins de garde | 1 |
| Invariant respecté | Oui |
| Lecture non répétable observée | Oui |

L'identifiant PostgreSQL propre à T1 n'a pas été relevé. Son identifiant logique T1 est utilisé pour représenter la transaction dans l'historique.

## 8. Analyse des versions MVCC

| Opération | nom | de_garde | xmin | xmax | ctid |
|---|---|---|---|---|---|
| Première lecture de T1 | Alami | TRUE | 856 | 0 | (0,32) |
| Premier UPDATE de T2 | Alami | FALSE | 858 | 0 | (0,34) |
| Deuxième UPDATE de T2 | Alami | FALSE | 858 | 0 | (0,35) |
| Deuxième lecture de T1 | Alami | FALSE | 858 | 0 | (0,35) |

La première lecture de T1 observe la version initiale créée par la transaction 856.

Le premier UPDATE de T2 produit une nouvelle version physique de la ligne Alami.

Le deuxième UPDATE produit également une nouvelle version physique, bien que la valeur logique de l'attribut de_garde reste FALSE.

Les deux nouvelles versions possèdent le même xmin, car elles sont créées par la même transaction 858.

Cependant, leurs ctid sont différents.

Après la validation de T2, la deuxième lecture de T1 observe la dernière version produite, caractérisée par xmin = 858 et ctid = (0,35).

### Limite de l'identification des versions par xmin

Cette observation montre que xmin identifie la transaction créatrice d'une version, mais ne constitue pas nécessairement un identifiant unique de cette version.

Une transaction peut produire plusieurs versions successives d'une même ligne.

Cette limite devra être prise en compte lors de la conception du collecteur d'historiques de WebIsoDetect.

L'utilisation de ctid permet de distinguer les versions physiques observées pendant cette expérience. Toutefois, ctid ne constitue pas un identifiant permanent de ligne.

## 9. État final observé

| nom | de_garde | xmin | xmax | ctid |
|---|---|---|---|---|
| Alami | FALSE | 858 | 0 | (0,35) |
| Bennani | TRUE | 856 | 0 | (0,33) |

La ligne Bennani reste inchangée.

La vérification finale de l'invariant a retourné :

    nb_de_garde | invariant_respecte
    ------------+--------------------
              1 | t

L'invariant métier est donc respecté.

## 10. Analyse du graphe de dépendances

L'ordonnancement logique simplifié des opérations principales est :

    r1(Alami, xmin=856, ctid=(0,32))
    w2(Alami, xmin=858, ctid=(0,34))
    w2(Alami, xmin=858, ctid=(0,35))
    c2
    r1(Alami, xmin=858, ctid=(0,35))
    c1

Cette représentation se concentre sur les opérations responsables de la lecture non répétable. Elle ne détaille pas les lectures effectuées par la requête de comptage de T2.

Les dépendances entre T1 et T2 sont les suivantes :

| Source | Destination | Type | Item |
|---|---|---|---|
| T1 | T2 | RW | Alami |
| T2 | T1 | WR | Alami |

Représentation du graphe :

    T1 -- RW(Alami) --> T2
    T2 -- WR(Alami) --> T1

La première lecture de T1 concerne une version remplacée par T2, ce qui produit une anti-dépendance RW.

La deuxième lecture de T1 concerne une version créée et validée par T2, ce qui produit une dépendance WR.

Les deux dépendances forment un cycle entre deux transactions validées.

Les deux écritures successives de T2 ne produisent pas de conflit WW entre transactions, puisqu'elles appartiennent à la même transaction.

L'exécution observée n'est donc pas sérialisable.

## 11. Interprétation

Sous READ COMMITTED, chaque instruction SELECT ordinaire dispose d'un nouvel instantané.

La modification validée par T2 devient ainsi visible lors de la deuxième lecture de T1.

T1 observe successivement les valeurs TRUE et FALSE sans avoir elle-même modifié la ligne Alami.

Cette observation caractérise une lecture non répétable.

Bien que l'exécution soit non sérialisable, l'invariant métier reste respecté puisque Bennani demeure de garde.

La préservation d'un invariant métier particulier ne suffit donc pas à démontrer la sérialisabilité d'une exécution.

## 12. Comparaison des quatre expériences

| Expérience | Isolation | Anomalie observée | Cycle entre transactions validées | Invariant respecté |
|---|---|---|---|---|
| A | REPEATABLE READ | Write Skew | RW + RW | Non |
| B | SERIALIZABLE | Aucune anomalie observée | Aucun | Oui |
| C | READ COMMITTED | Write Skew | RW + RW | Non |
| D | READ COMMITTED | Non-repeatable Read | RW + WR | Oui |

## 13. Conclusion

La lecture non répétable a été reproduite avec succès sous READ COMMITTED en utilisant la table recherche.gardes.

La transaction T1 a observé deux valeurs différentes de la ligne Alami pendant la même transaction.

L'analyse manuelle des versions MVCC a permis d'identifier un cycle composé d'une anti-dépendance RW et d'une dépendance WR.

L'expérience démontre également qu'une anomalie d'isolation peut être observée sans violation de l'invariant métier.

Enfin, les deux UPDATE successifs réalisés par T2 ont mis en évidence les limites de l'utilisation de xmin comme identifiant unique de version.

Les résultats correspondent à une exécution manuelle. Le graphe est déduit des opérations et des versions observées, et non produit automatiquement par le collecteur.

## 14. Fichiers associés

- exp_D_RC_S1.txt
- exp_D_RC_S2.txt
- exp_D_RC_summary.md

## 15. Documentation technique

- PostgreSQL 16 : Transaction Isolation  
  https://www.postgresql.org/docs/16/transaction-iso.html

- PostgreSQL 16 : System Columns  
  https://www.postgresql.org/docs/16/ddl-system-columns.html
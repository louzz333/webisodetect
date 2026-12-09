# Expérience A : reproduction du Write Skew

## Environnement

- Date : 06/12/2026
- SGBD : PostgreSQL 16.15
- Base de données : concurrence
- Table : recherche.gardes
- Niveau d'isolation : REPEATABLE READ
- Nombre de transactions concurrentes : 2

## Objectif

Vérifier si le niveau d'isolation REPEATABLE READ permet l'apparition d'un Write Skew dans le scénario des médecins de garde.

## Invariant métier

Au moins un médecin doit rester de garde après la validation des transactions.

## Résultats expérimentaux

| Indicateur | Résultat |
|---|---|
| Nombre initial de médecins de garde | 2 |
| Nombre observé par T1 | 2 |
| Nombre observé par T2 | 2 |
| xmin initial | 843 |
| XID de T1 | 844 |
| XID de T2 | 845 |
| Transactions validées | 2 |
| Transactions abandonnées | 0 |
| État final d'Alami | FALSE |
| État final de Bennani | FALSE |
| Nombre final de médecins de garde | 0 |
| Invariant respecté | Non |

## Interprétation

Les deux transactions ont consulté le même état initial avant de modifier chacune une ligne différente. Le mécanisme d'isolation par instantané de PostgreSQL leur a permis de valider leurs modifications sans conflit d'écriture direct.

Le graphe de dépendances comporte deux anti-dépendances RW :

- T1 vers T2 concernant la ligne Bennani.
- T2 vers T1 concernant la ligne Alami.

La présence de ce cycle démontre que l'exécution n'est pas sérialisable.

## Conclusion

Le Write Skew a été reproduit avec succès sous REPEATABLE READ. La stabilité des instantanés ne garantit pas la préservation de l'invariant métier.

Ce résultat correspond à une exécution manuelle. Les répétitions automatisées permettront ultérieurement d'étudier la fréquence de l'anomalie dans les conditions expérimentales retenues.

Les sorties des deux sessions sont conservées séparément. Elles ne constituent pas encore un historique global horodaté produit automatiquement par le collecteur.
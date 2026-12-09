# Note de recherche M1 : isolation transactionnelle et anomalies dans PostgreSQL

## Objectif et méthodologie

Cette étude examine les garanties d'isolation transactionnelle de PostgreSQL 16 à travers un scénario de gestion des médecins de garde. L'invariant métier impose qu'au moins un médecin reste de garde. Deux transactions indépendantes consultent l'état initial avant de modifier chacune un médecin différent. Une barrière synchronise les lectures afin de contrôler les conditions d'apparition du Write Skew.

## Résultats expérimentaux

La campagne comprend 61 essais, dont 20 pour chacun des scénarios A, B et C et un pour le scénario D.

| Scénario | Isolation | Essais | Commits | Abandons 40001 | Violations |
|---|---|---:|---:|---:|---:|
| A | REPEATABLE READ | 20 | 40 | 0 | 20 |
| B | SERIALIZABLE | 20 | 20 | 20 | 0 |
| C | READ COMMITTED | 20 | 40 | 0 | 20 |
| D | READ COMMITTED | 1 | 2 | 0 | 0 |

Sous REPEATABLE READ, PostgreSQL utilise Snapshot Isolation. Le mécanisme MVCC assure une visibilité stable des données, mais n'empêche pas certaines anomalies de sérialisation. Les transactions modifiant des lignes distinctes peuvent toutes deux être validées malgré la violation de l'invariant métier. Ce phénomène, appelé Write Skew, a été observé dans les 20 essais du scénario A, ainsi que dans les 20 essais du scénario C sous READ COMMITTED.

Sous SERIALIZABLE, PostgreSQL utilise Serializable Snapshot Isolation (SSI). Ce mécanisme surveille les dépendances susceptibles de conduire à une exécution non sérialisable. Dans chacun des 20 essais du scénario B, une transaction a été abandonnée avec le SQLSTATE 40001, préservant ainsi l'invariant. Aucun retry automatique n'a été effectué afin d'observer directement ce comportement.

Le scénario D montre qu'une transaction READ COMMITTED peut observer deux valeurs différentes d'une même ligne après la validation d'une modification concurrente. Cette lecture non répétable apparaît malgré le respect de l'invariant métier.

## Conclusion et limites

Les expériences illustrent la différence entre stabilité des lectures, respect d'un invariant métier et sérialisabilité. Les 61 historiques collectés constituent une base expérimentale pour l'analyse des graphes de dépendances de WebIsoDetect.

Les résultats restent propres au protocole étudié. Le taux d'abandon observé sous SERIALIZABLE ne peut pas être généralisé à toutes les applications PostgreSQL. Le scénario D, exécuté une seule fois, constitue une démonstration qualitative.

## Références

- PostgreSQL 16, section 13.2, Transaction Isolation : https://www.postgresql.org/docs/16/transaction-iso.html
- PostgreSQL 16, section 13.5, Serialization Failure Handling : https://www.postgresql.org/docs/16/mvcc-serialization-failure-handling.html
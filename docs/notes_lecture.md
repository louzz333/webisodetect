# Notes de lecture et méthodologie Q3 (Membre 5)

## 1. Synthèse des quatre articles de référence

### Berenson et al. (1995) — *A Critique of ANSI SQL Isolation Levels* (ACM SIGMOD)
- **Problème :** Les définitions des niveaux d'isolation de la norme SQL-92 reposent sur trois phénomènes informels (lectures sales, lectures non répétables, fantômes) et supposent à tort que leur absence garantit la sérialisabilité. Différents SGBD interprètent ces définitions de manière divergente.
- **Technique :** Formalisation de phénomènes précis (`A1`–`A3`, `P1`–`P4`, `A5A`, `A5B`) et définition formelle de **Snapshot Isolation (SI)** basée sur un instantané par transaction et la règle *First-Committer-Wins* (détection des conflits écriture-écriture uniquement).
- **Lien avec WebIsoDetect :** L'anomalie **A5B (Write Skew)** correspond exactement à notre scénario des médecins de garde : deux transactions lisent un même état (`Alami=TRUE, Bennani=TRUE`) et modifient des lignes disjointes (`Alami` vs `Bennani`), ce que *First-Committer-Wins* laisse passer sous `REPEATABLE READ` (implémenté par SI dans PostgreSQL).
- **Ce que nous réutilisons :** Le cadre conceptuel expliquant pourquoi `REPEATABLE READ` évite les lectures non répétables et conflits WW mais autorise le Write Skew.
- **Limites :** La formulation initiale reste orientée vers des phénomènes sur des verrous/versions spécifiques et ne fournit pas de graphe général unifié applicable à tout historique.

### Adya (2000) — *Weak Consistency: A Generalized Theory and Optimistic Implementations for Distributed Transactions* (Thèse MIT)
- **Problème :** Définir les niveaux d'isolation indépendamment d'un mécanisme particulier (verrous 2PL ou estampilles), afin de caractériser précisément les anomalies sous des implémentations optimistes ou multiversions (MVCC).
- **Technique :** Définition du **Dependency Serialization Graph (DSG)** sur les transactions validées, avec trois types de dépendances entre `Ti` et `Tj` : `wr` (écriture-lecture), `ww` (écriture-écriture) et **`rw` (anti-dépendance lecture-écriture)** lorsqu'une transaction lit une version antérieure à une écriture concurrente. La sérialisabilité interdit tout cycle dans le DSG.
- **Lien avec WebIsoDetect :** C'est le fondement théorique de l'analyseur du Membre 4 (`analyzer/`) et de notre format d'historique (`collector/trace.py` avec `xmin`). Le Write Skew des médecins produit un cycle composé uniquement de deux anti-dépendances `T1 →rw T2 →rw T1` sans aucun arc `ww`.
- **Ce que nous réutilisons :** Les définitions exactes des arcs `ww`, `wr`, `rw` et la détection d'anomalies par recherche de cycles dans le DSG.
- **Limites :** La construction exacte du graphe suppose d'observer les versions lues/écrites et l'ordre des versions ; les prédicats non satisfaits (lignes fantômes) restent difficiles à tracer sans instrumentation dédiée.

### Warszawski & Bailis (2017) — *ACIDRain: Concurrency-Related Attacks on Database-Backed Web Applications* (ACM SIGMOD)
- **Problème :** Les applications web s'appuient souvent par défaut sur des niveaux d'isolation faibles (`READ COMMITTED`) et des séquences *lecture puis écriture* côté application, laissant des failles exploitables par des requêtes HTTP simultanées.
- **Technique :** Formalisation des attaques **ACIDRain** (exploitation automatisée de *race conditions* / anomalies d'isolation via requêtes web concurrentes) et méthode d'analyse dynamique **2AD** (*Abstract Anomaly Detection*) sur traces d'accès SQL, ayant révélé 22 vulnérabilités critiques dans 12 applications e-commerce open source.
- **Lien avec WebIsoDetect :** Notre endpoint FastAPI `POST /medecins/{nom}/quitter` reproduit exactement ce motif applicatif vulnérable (*check-then-act* en deux requêtes SQL sous une transaction faiblement isolée) déclenché par des clients concurrents.
- **Ce que nous réutilisons :** L'idée de reproduire l'anomalie depuis une API web avec chevauchement contrôlé et d'analyser les traces collectées pour détecter les exécutions non sérialisables.
- **Limites :** La méthode 2AD repose sur des traces dynamiques : ce qui n'est pas exécuté pendant les tests ou pas tracé n'est pas détecté.

### Kingsbury & Alvaro (2020) — *Elle: Inferring Isolation Anomalies from Experimental Observations* (VLDB 2021)
- **Problème :** Vérifier expérimentalement les garanties d'isolation de bases distribuées sans souffrir de l'explosion combinatoire des vérificateurs d'états (NP-complets) limités à quelques centaines de transactions.
- **Technique :** Inférence d'un graphe de dépendances de style Adya (`ww`, `wr`, `rw`) à partir d'observations clients et d'encodages de valeurs (listes en ajout seul, registres) permettant de retrouver l'ordre des versions, puis détection rapide de cycles avec témoins explicables.
- **Lien avec WebIsoDetect :** Notre approche combine l'idée de reconstruction du graphe à partir de traces réelles et l'exploitation directe de la colonne système `xmin` de PostgreSQL pour connaître la version lue sans modifier le modèle de données métier.
- **Ce que nous réutilisons :** Le principe de séparation entre exécution/collecte des traces et inférence du graphe par analyse de cycles, ainsi que l'attention portée aux limites d'observabilité.
- **Limites :** Elle nécessite des charges spécialement structurées (listes/registres) pour inférer les versions quand la base ne les expose pas ; dans notre cas, `xmin` évite ce codage mais ne trace pas les lignes absentes d'un prédicat (fantômes) ni les écritures intermédiaires d'une même transaction.

---

## 2. Méthodologie expérimentale (Q3)

- **Échauffement et répétitions :** Chaque variante est précédée de `warmup = 10` paires concurrentes pour stabiliser le cache et le pool de connexions PostgreSQL, suivies de `60` paires mesurées (`120` transactions par variante, soit `600` transactions mesurées au total).
- **Charge identique et comparable :** Toutes les variantes exécutent exactement le même scénario (T1 tente de passer `Alami` à `FALSE`, T2 tente de passer `Bennani` à `FALSE` sur une table réinitialisée à 2 médecins de garde) avec synchronisation par barrière sur la première tentative.
- **Mesure honnête de `SERIALIZABLE` :** Nous ne supposons pas a priori que `SERIALIZABLE` est « toujours plus lent » ; nous mesurons le débit, la latence médiane, la latence p95 (incluant le coût des réessais après `SQLSTATE 40001`) et les comparons aux résultats enregistrés dans `results/bench/summary.csv`.

## 3. Quelle correction est minimale pour « au moins un médecin de garde » ?

Trois stratégies ont été implémentées (`experiments/fixes.py`, `sql/01_compteur.sql`) et testées :

1. **`SELECT ... FOR UPDATE` ciblé (sous `READ COMMITTED`) :**
   - *Mécanisme :* Verrouille les lignes `de_garde = TRUE` dans un ordre déterministe (`ORDER BY nom`) avant le test `len(presents) >= 2`. Sous `READ COMMITTED`, T2 attend la validation de T1 puis réévalue le prédicat `WHERE de_garde = TRUE`, observe qu'il ne reste qu'un médecin et refuse proprement le départ sans erreur SQL.
   - *Minimalité :* C'est la **correction applicative minimale** pour cet invariant précis : une seule clause ajoutée au `SELECT`, aucun changement de schéma, aucun réessai `40001` à gérer. *Attention :* elle repose sur le fait que chaque développeur modifiant `gardes` pense à poser ce verrou explicite, et suppose `READ COMMITTED` (sous `REPEATABLE READ`, l'attente sur une ligne modifiée déclencherait `40001`).

2. **Contrainte multi-lignes par table compteur (`recherche.garde_compteur` + `CHECK (nb_de_garde >= 1)`) :**
   - *Pourquoi pas un simple `CHECK` sur `gardes` :* Un `CHECK` SQL ne porte que sur la ligne courante ; il ne peut pas vérifier une somme ou un compte sur plusieurs lignes.
   - *Mécanisme :* Un trigger maintient un compteur matérialisé dans `garde_compteur (id=1)` doté d'un `CHECK (nb_de_garde >= 1)`. Les écritures concurrentes se sérialisent sur cette ligne compteur et la deuxième tentative de passer à 0 échoue immédiatement avec `SQLSTATE 23514` (`check_violation`).
   - *Minimalité :* C'est la **correction minimale au niveau schéma/base de données** lorsque plusieurs endpoints ou clients SQL peuvent modifier `gardes`, car l'invariant est garanti indépendamment du code applicatif (au prix d'une sérialisation globale sur la ligne compteur et de la gestion de `23514`).

3. **`SERIALIZABLE` + réessai (`SQLSTATE 40001`) :**
   - *Mécanisme :* PostgreSQL (SSI) détecte les anti-dépendances `rw` dangereuses et annule une transaction pivot avec `40001` ; l'application relance la transaction après `ROLLBACK`.
   - *Minimalité :* Ce n'est pas la moins coûteuse pour une seule requête ciblée (à cause des annulations `40001` et des boucles de réessai sous forte contention), mais c'est la **solution générale minimale** lorsque l'on veut protéger automatiquement tout un ensemble d'invariants complexes sans raisonner sur chaque verrou.

# Étude des logs PostgreSQL (Membre 3)

**Question :** les logs de PostgreSQL suffisent-ils à reconstruire le graphe de dépendances
entre transactions, ou faut-il un collecteur ?

**Réponse courte :** non, ils ne suffisent pas. Ils donnent le texte des requêtes et permettent
de regrouper les lignes par transaction, mais ils ne disent ni quelles lignes ont été lues, ni
quelle version, et leur ordre peut différer de l'ordre réel d'exécution.

## Méthode

- Environnement du professeur (PostgreSQL 16, conteneur `tp_conc_pg`), sans modification du
  dossier `tp-concurrence` : les réglages sont ajoutés par `docker-compose.override.yml`.
- Réglages : `log_statement = all` et
  `log_line_prefix = '%m [%p] xid=%x vxid=%v '` (horodatage en ms, PID de la session,
  identifiant de transaction, identifiant virtuel de transaction).
- Scénario : le write skew des médecins (`collector/demo_write_skew.py`), lancé une fois en
  REPEATABLE READ et une fois en SERIALIZABLE. Pour chaque exécution, on compare le log
  (`results/logs/`) avec l'historique du collecteur (`results/histories/`), qui portent le même
  `run_id`.

```bash
docker compose -f docker-compose.yml -f ../webisodetect/docker-compose.override.yml up -d
DEBUT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
python -m collector.demo_write_skew --run-id WS-RR-logs
docker logs tp_conc_pg --since "$DEBUT" > results/logs/WS-RR-logs.txt 2>&1
# idem avec --isolation SERIALIZABLE --run-id WS-S-logs
```

## Observations

### 1. Les lignes lues n'apparaissent pas

Pour la lecture « qui est de garde ? », le log contient seulement le texte de la requête et
la valeur du paramètre :

```
[142] xid=0 vxid=4/2 LOG:  execute <unnamed>: SELECT "nom", xmin::text, "de_garde" FROM "recherche"."gardes" WHERE de_garde = $1 ORDER BY "nom"
[142] xid=0 vxid=4/2 DETAIL:  parameters: $1 = 't'
```

Rien n'indique que la requête a renvoyé Alami et Bennani. Le collecteur, lui, enregistre une
lecture par ligne renvoyée (`r gardes:Alami`, `r gardes:Bennani`). Sans cette information,
l'analyseur ne peut pas tracer l'arc T1 → T2 quand T2 écrit Bennani.

### 2. La version lue n'apparaît pas

Dans l'exécution WS-RR-logs, les quatre lectures portent sur la version 779 (historique du
collecteur). Le nombre 779 n'apparaît nulle part dans le log, même sur la ligne de la remise à
zéro qui a créé cette version (`[140] xid=0 … UPDATE recherche.gardes SET de_garde = TRUE`).

### 3. Le xid n'apparaît qu'au COMMIT

Toutes les lignes affichent `xid=0`, y compris les lignes `UPDATE`, sauf les lignes `COMMIT` :

```
[142] xid=0   vxid=4/2  LOG:  execute <unnamed>: UPDATE "recherche"."gardes" SET "de_garde" = $1 WHERE "nom" = $2 …
[142] xid=0   vxid=4/2  DETAIL:  parameters: $1 = 'f', $2 = 'Alami'
[142] xid=780 vxid=4/2  LOG:  statement: COMMIT
```

Le xid est attribué pendant l'exécution de la première écriture, donc après l'écriture de la
ligne de log. Une transaction qui ne fait que lire (session `[143]`, vérification finale) garde
`xid=0` du début à la fin. En revanche, `vxid` est présent sur toutes les lignes et permet de
regrouper les requêtes d'une même transaction. Le nom « T1 » ou « T2 » n'apparaît jamais : on
ne peut l'associer à une session qu'en lisant le contenu des requêtes (paramètre `'Alami'`).

### 4. L'ordre du log n'est pas l'ordre réel

Le log écrit sa ligne quand la requête arrive ; le collecteur note l'opération quand elle se
termine (`seq`). Les deux ordres diffèrent dans nos deux exécutions :

| Exécution | Ordre dans le log | Ordre réel (collecteur) |
|---|---|---|
| WS-RR-logs | COMMIT de T2 ([141]), puis COMMIT de T1 ([142]) | T1 valide (seq 7), puis T2 (seq 8) |
| WS-S-logs | COMMIT de T1 ([335]), puis COMMIT de T2 ([334]) | T2 valide (seq 7), puis T1 annulée (seq 8) |

Les horodatages ne permettent pas de trancher : dans WS-RR-logs, les deux lectures et les deux
écritures portent la même heure à la milliseconde (`17:49:46.754`).

### 5. Une ligne « COMMIT » ne veut pas dire que la transaction a validé

En SERIALIZABLE, les deux transactions ont une ligne `statement: COMMIT`. L'échec de T1
n'apparaît qu'ensuite :

```
[335] xid=783 vxid=4/4 LOG:  statement: COMMIT
[334] xid=784 vxid=3/64 LOG:  statement: COMMIT
[335] xid=783 vxid=4/4 ERROR:  could not serialize access due to read/write dependencies among transactions
[335] xid=783 vxid=4/4 DETAIL:  Reason code: Canceled on identification as a pivot, during commit attempt.
[335] xid=783 vxid=4/4 HINT:  The transaction might succeed if retried.
```

Le log montre donc l'annulation (message, raison, conseil de réessai), mais pas le code
SQLSTATE lui-même : il faudrait ajouter `%e` au `log_line_prefix`. Le collecteur enregistre
directement `T1 a 40001`.

## Synthèse

| Information nécessaire au graphe | Logs (`log_statement = all`) | Collecteur |
|---|---|---|
| Texte des requêtes | ✅ | ✅ (via les opérations) |
| Regrouper les requêtes par transaction | ✅ avec `vxid` | ✅ (`tx`) |
| Lignes lues par une lecture par prédicat | ❌ | ✅ un `r` par ligne |
| Version lue (qui a écrit la valeur lue) | ❌ | ✅ `xmin` |
| xid de la transaction | ⚠️ seulement au COMMIT, jamais pour une transaction en lecture seule | ✅ via les écritures |
| Ordre réel des opérations | ❌ ordre d'arrivée, ms identiques | ✅ `seq` à la fin de chaque opération |
| Issue de la transaction | ⚠️ à déduire des lignes ERROR, sans code par défaut | ✅ `c` ou `a` + SQLSTATE |

## Limites de cette étude

- Deux exécutions observées, sur une machine. Les écarts d'ordre dépendent du moment exact où
  chaque requête se termine ; ils ne se reproduisent pas forcément à chaque exécution.
- `log_statement = all` journalise toutes les requêtes : à éviter en production (volume, données
  sensibles dans les paramètres).
- `pg_stat_statements` n'a pas été étudié en pratique : il agrège les statistiques par requête,
  donc il ne garde pas l'ordre ni le détail par transaction.

## Fichiers

- `results/logs/WS-RR-logs.txt`, `results/logs/WS-S-logs.txt` : logs bruts
- `results/histories/WS-RR-logs.jsonl`, `results/histories/WS-S-logs.jsonl` : historiques du
  collecteur pour les mêmes exécutions
- `docker-compose.override.yml` : réglages de journalisation

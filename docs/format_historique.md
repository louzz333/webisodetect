# Format commun de l'historique (Membre 3)

Un **historique** est la liste ordonnée des opérations d'une exécution : lectures, écritures,
validations et annulations. C'est la seule entrée de l'analyseur (M4). Les deux sources du
projet produisent ce même format :

- **mode A** : les ordonnancements théoriques de la table `ops` du professeur
  (`adapters/ops_table.py`) ;
- **mode B** : les exécutions réelles sur PostgreSQL, enregistrées par le collecteur
  (`collector/trace.py`), depuis le runner de M1 ou l'API de M2.

## Fichier

- **JSON Lines** (`.jsonl`) : une opération par ligne, encodée en UTF-8.
- **Un fichier par exécution**, nommé d'après son `run_id` :
  `results/histories/<run_id>.jsonl` (mode B) et `results/histories/ops/<sched>.jsonl` (mode A).
- Les lignes sont triées par `seq`.

## Champs

| Champ | Type | Obligatoire | Signification |
|---|---|---|---|
| `run_id` | texte | oui | Nom de l'exécution (`WS-RR-001`) ou de l'ordonnancement (`Sa`) |
| `seq` | entier ≥ 1 | oui | Ordre global des opérations de l'exécution, sans trou ni doublon |
| `t` | nombre | mode B | Horodatage de fin d'opération (secondes Unix). Indicatif : c'est `seq` qui fait foi |
| `tx` | texte | oui | Nom de la transaction : `T1`, `T2`… |
| `op` | `r`, `w`, `c`, `a` | oui | Lecture, écriture, validation (commit), annulation (abort) |
| `item` | texte ou `null` | pour `r` et `w` | Donnée concernée, au format `table:clé` (ex. `gardes:Alami`) ; `null` pour `c` et `a` |
| `version` | texte ou `null` | pour `r` en mode B | `xid:<n>` = xmin de la ligne. Sur un `r` : transaction qui a écrit la version lue. Sur un `w` : xid de la transaction qui écrit |
| `valeur` | toute valeur JSON | non | Valeur lue (sur un `r`) |
| `nouvelle_valeur` | toute valeur JSON | non | Valeur écrite (sur un `w`) |
| `isolation` | texte ou `null` | mode B | `READ COMMITTED`, `REPEATABLE READ` ou `SERIALIZABLE` ; `null` en mode A |
| `sqlstate` | texte ou `null` | sur un `a` | Code d'erreur qui a causé l'annulation (ex. `40001`, `40P01`) |

En mode A, il n'y a pas de MVCC : `version`, `valeur`, `nouvelle_valeur`, `isolation`, `sqlstate`
et `t` valent `null` ou sont absents. `item` reprend la donnée du professeur (`A`, `X`…).

## Exemple réel

Exécution `WS-RR-logs` (write skew des médecins en REPEATABLE READ, conteneur `tp_conc_pg`) :

| seq | tx | op | item | version |
|---|---|---|---|---|
| 1 | T1 | r | gardes:Alami | xid:779 |
| 2 | T1 | r | gardes:Bennani | xid:779 |
| 3 | T2 | r | gardes:Alami | xid:779 |
| 4 | T2 | r | gardes:Bennani | xid:779 |
| 5 | T1 | w | gardes:Alami | xid:780 |
| 6 | T2 | w | gardes:Bennani | xid:781 |
| 7 | T1 | c | | |
| 8 | T2 | c | | |

Une ligne du fichier (champ `t` omis ici pour la lisibilité) :

```json
{"run_id": "WS-RR-logs", "seq": 5, "tx": "T1", "op": "w", "item": "gardes:Alami", "version": "xid:780", "valeur": null, "nouvelle_valeur": false, "isolation": "REPEATABLE READ", "sqlstate": null}
```

## Règles qu'un historique valide respecte

1. Les `seq` d'une exécution vont de 1 à N, sans trou ni doublon.
2. Chaque transaction se termine par **exactement un** `c` ou un `a`, et n'a plus d'opération
   après.
3. Les opérations `c` et `a` ont `item = null`.
4. En mode B, chaque `r` porte une `version`. Chaque `w` porte le xid de sa propre transaction.
5. Un même xid n'appartient jamais à deux transactions.
6. Une écriture refusée par PostgreSQL n'est **pas** enregistrée : on trouve seulement le `a` qui
   suit, avec son `sqlstate`.

## Choix de conception

**`seq` est attribué quand l'opération se termine.** Une écriture bloquée par un verrou reçoit son
numéro au moment où elle a réellement eu lieu. C'est l'ordre réel. Ni le xid ni l'ordre des logs
ne le donnent : dans `WS-RR-logs`, T2 a le xid 781 mais les logs montrent son COMMIT avant celui de
T1, alors que T1 a validé en premier (voir `docs/etude_logs.md`).

**Lecture par prédicat : une opération `r` par ligne renvoyée.** Pour `SELECT … WHERE de_garde`,
le collecteur récupère les lignes elles-mêmes (clé, xmin, valeur) et enregistre une lecture pour
chacune. Un simple `count(*)` ne dirait pas quelles lignes ont été lues, et l'analyseur ne
pourrait pas tracer les arcs RW du write skew.

**`version` = xmin.** Le xmin d'une ligne est l'identifiant de la transaction qui a créé cette
version. Il dit donc qui a écrit la valeur lue, ce qui permet de construire les arcs WR et RW
sous MVCC, où l'ordre des opérations ne suffit pas (Atelier 2, §4.0 : le même S0 équivaut à
T1 ; T2 avec verrous, mais à T2 ; T1 en lecture simple).

**Seules les transactions validées comptent dans le graphe.** L'historique garde tout (y compris
le `w` puis le `a` d'une transaction annulée en SERIALIZABLE) ; c'est l'analyseur qui écarte les
transactions annulées. Convention commune à l'annexe A (sur `S_irrecouvrable`, aucun arc).

## Traduire les versions pour l'analyseur

L'analyseur (mode B) raisonne en noms de transactions. `adapters/history.py` fait la traduction
automatiquement, sans saisie à la main :

- un xid présent sur un `w` de Tk correspond à `Tk` ;
- un xid lu mais écrit par aucune transaction de l'exécution correspond à `initial` (version créée
  avant l'exécution, par exemple par la remise à zéro).

```python
from adapters.history import charger
from analyzer.graph import from_rows
from analyzer.report import analyze, format_report

rows, xid_map = charger("results/histories/WS-RR-logs.jsonl")
print(format_report(analyze(from_rows(rows), mode="B")))
```

Dans les opérations renvoyées, `version` contient déjà `T1`, `T2` ou `initial`, et le xid
d'origine est conservé dans `xid`.

## Limites connues

- **Lignes fantômes non tracées** : une lecture par prédicat n'enregistre que les lignes renvoyées,
  pas celles qui ne vérifient pas la condition ni celles insérées ensuite.
- **xmin et version physique** : deux UPDATE de la même ligne dans une transaction créent deux
  versions physiques avec le même xmin (observé par M1, ctid différents). Sans effet sur un graphe
  entre transactions, puisque les autres transactions ne voient jamais la version intermédiaire.
- **Relecture de sa propre écriture** : le xmin lu est alors le xid de la transaction elle-même ;
  l'analyseur l'ignore (pas d'arc d'une transaction vers elle-même).
- **Versions gelées** : après un `VACUUM FREEZE`, une ligne peut afficher un xmin spécial. Elle est
  alors traitée comme `initial`, ce qui est correct pour une version antérieure à l'exécution.
- **Ce qui n'est pas passé par le collecteur n'existe pas** : une requête exécutée hors du
  collecteur pendant l'exécution n'apparaît pas dans l'historique.

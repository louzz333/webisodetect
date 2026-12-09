# Notes M2 — Application web FastAPI et concurrence HTTP

## 1. Niveau d'isolation, commit/rollback et réessai avec `psycopg`

Dans ce projet, le pilote utilisé par `collector/trace.py` est **`psycopg` (v3)**. Pour fixer le niveau d'isolation et tracer chaque opération sans décalage, le collecteur active `conn.autocommit = True` et pilote explicitement les instructions SQL `BEGIN ISOLATION LEVEL <NIVEAU>`, `COMMIT` et `ROLLBACK` via le gestionnaire de contexte `col.transaction(conn, tx=..., isolation=...)` :

- **Validation (`COMMIT`)** : exécutée automatiquement à la sortie normale du bloc `with`. En `SERIALIZABLE`, PostgreSQL peut détecter une anomalie de sérialisation au moment du `COMMIT` et lever `psycopg.Error` avec `sqlstate == "40001"` ; dans ce cas, la transaction est déjà terminée côté serveur (le collecteur enregistre `a` sans envoyer de `ROLLBACK` inutile).
- **Annulation (`ROLLBACK`)** : si une exception survient avant la fin du bloc (par exemple `40001` sur l'`UPDATE`), le collecteur exécute `ROLLBACK` et trace `a` avec le `sqlstate`.
- **Réessai (`/medecins/{nom}/quitter_corrige`)** : sur `SQLSTATE 40001`, l'endpoint recommence une nouvelle transaction (avec une nouvelle connexion/session ou un nouveau `BEGIN`) jusqu'à **3 tentatives** après un court délai aléatoire (backoff). Chaque tentative porte un identifiant distinct dans l'historique (`T2`, `T2#2`, `T2#3`), car en PostgreSQL il s'agit bien d'une nouvelle transaction physique.

## 2. Chevauchement de deux requêtes HTTP et synchronisation du test

Deux requêtes HTTP envoyées l'une après l'autre (ou même par deux threads sans synchronisation) ne se chevauchent pas forcément dans PostgreSQL : une transaction locale simple s'exécute en quelques millisecondes, si bien que la première peut lire, écrire et valider avant que la seconde n'ouvre sa transaction.

Pour garantir le chevauchement **lecture-avant-écriture** dans `experiments/test_http.py` :
1. **Une barrière (`threading.Barrier(2)`)** côté client synchronise les deux threads afin que les deux requêtes `POST` partent au même instant.
2. **Des endpoints synchrones (`def`)** dans FastAPI permettent à `uvicorn` d'exécuter les deux requêtes dans des threads séparés plutôt que de bloquer la boucle `asyncio`.
3. **`think_time_ms` (ex. `500` ms)** suspend chaque transaction **après** `read_where` et **avant** `write`/`COMMIT`, assurant que les deux transactions prennent leur instantané alors qu'aucune n'a encore écrit.

## 3. Commandes PowerShell exactes pour lancer l'API et les tests

Depuis la racine `webisodetect/`, avec le conteneur `tp_conc_pg` démarré et l'environnement virtuel activé :

```powershell
.\.venv\Scripts\Activate.ps1

# (Optionnel) Lancer l'API manuellement dans un terminal dédié :
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Lancer les tests HTTP (démarre l'API automatiquement si besoin) :
python -m experiments.test_http --isolation "REPEATABLE READ"
python -m experiments.test_http --isolation SERIALIZABLE
python -m experiments.test_http --corrige
python -m experiments.test_http --isolation "REPEATABLE READ" --repetitions 5
```

## 4. Limites honnêtes et lecture à compléter

- **Prototype contrôlé** : cette API est un prototype expérimental minimal sur une table de deux lignes (`recherche.gardes`), avec `think_time_ms` artificiel et un dictionnaire de collecteurs en mémoire (un seul processus `uvicorn`, sans authentification ni persistance des collecteurs après redémarrage). Ce n'est pas une application web de production.

## ACIDRain (Warszawski et Bailis, SIGMOD 2017)

Sources consultees : resume et introduction de l'article, billets de synthese (The Morning Paper, Cockroach Labs). Texte integral non lu en entier : points marques (a verifier) a confirmer.

- Probleme : les transactions sont censees proteger les donnees, mais beaucoup d'applications web utilisent des niveaux d'isolation faibles ou des transactions mal employees. Un faible trafic masque ces erreurs. Un attaquant peut, via l'API publique, envoyer des requetes concurrentes a haut debit et provoquer un acces non serialisable. Les auteurs nomment cela une attaque ACIDRain.
- Technique : 2AD (Abstract Anomaly Detection), methode independante du langage, qui analyse des traces SQL d'activite normale pour reperer des anomalies liees au niveau d'isolation ou a la portee des transactions.
- Resultats : 12 applications d'e-commerce etudiees, 22 attaques critiques (inventaire corrompu, cartes cadeaux depensees plusieurs fois, vol de stock). D'apres Cockroach Labs, 5 bugs auraient ete evites par un niveau d'isolation plus eleve, et une application sur 3 seulement utilisait correctement SELECT FOR UPDATE.
- Lien avec notre endpoint : POST /medecins/{nom}/quitter compte les medecins de garde puis ecrit. Deux requetes HTTP simultanees le rendent non serialisable en REPEATABLE READ (WS-HTTP-RR-01 : invariant casse). C'est le meme schema "verifier puis agir" que dans les applications etudiees. Il ressemble a une anomalie liee au niveau d'isolation (la transaction existe, mais son niveau ne suffit pas). Cette classification est notre interpretation (a verifier dans la section de l'article sur les anomalies).
- Difference avec notre approche : 2AD part de traces SQL. Nous tracons au niveau applicatif avec la version lue (xmin), parce que les logs seuls ne disent pas quelles lignes ont ete lues (voir docs/etude_logs.md de M3).
- Limites : notre prototype est controle (delai de reflexion, barriere) et ne prouve rien sur une application reelle.

-- =====================================================================
-- Atelier 2 — Partie 3 : analyseur d'ordonnancements en SQL
-- À exécuter dans psql :  \i analyseur.sql   (ou copier-coller)
-- =====================================================================

-- ---------------------------------------------------------------------
-- Q1 — Les paires en conflit
-- Conflit = transactions différentes + même donnée + au moins une écriture
-- ---------------------------------------------------------------------
-- (1) La requête testée avec une valeur fixe :
-- SELECT o1.op || o1.tx || '(' || o1.item || ')' AS op1,
--        o2.op || o2.tx || '(' || o2.item || ')' AS op2,
--        upper(o1.op) || '-' || upper(o2.op)     AS type_conflit,
--        'T' || o1.tx || ' -> T' || o2.tx        AS arc
-- FROM ops o1
-- JOIN ops o2 ON o2.sched = o1.sched
--            AND o2.pos  > o1.pos
--            AND o2.tx  <> o1.tx
--            AND o2.item = o1.item
--            AND 'w' IN (o1.op, o2.op)
-- WHERE o1.sched = 'Sb' AND o1.op IN ('r','w') AND o2.op IN ('r','w')
-- ORDER BY o1.pos, o2.pos;

-- (2)(3) La fonction :
DROP FUNCTION IF EXISTS conflits(text);
CREATE OR REPLACE FUNCTION conflits(p_sched TEXT)
RETURNS TABLE (op1 TEXT, op2 TEXT, type_conflit TEXT, arc TEXT)
LANGUAGE sql AS $$
    SELECT o1.op || o1.tx || '(' || o1.item || ')',
           o2.op || o2.tx || '(' || o2.item || ')',
           upper(o1.op) || '-' || upper(o2.op),
           'T' || o1.tx || ' -> T' || o2.tx
    FROM ops o1
    JOIN ops o2 ON o2.sched = o1.sched
               AND o2.pos  > o1.pos          -- o1 avant o2
               AND o2.tx  <> o1.tx           -- (1) transactions différentes
               AND o2.item = o1.item         -- (2) même donnée
               AND 'w' IN (o1.op, o2.op)     -- (3) au moins une écriture
    WHERE o1.sched = p_sched
      AND o1.op IN ('r','w') AND o2.op IN ('r','w')
    ORDER BY o1.pos, o2.pos;
$$;

-- ---------------------------------------------------------------------
-- Q2 — Le graphe de précédence : arcs distincts (de, vers)
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS graphe(text);
CREATE OR REPLACE FUNCTION graphe(p_sched TEXT)
RETURNS TABLE (de INT, vers INT)
LANGUAGE sql AS $$
    SELECT DISTINCT o1.tx, o2.tx
    FROM ops o1
    JOIN ops o2 ON o2.sched = o1.sched
               AND o2.pos  > o1.pos
               AND o2.tx  <> o1.tx
               AND o2.item = o1.item
               AND 'w' IN (o1.op, o2.op)
    WHERE o1.sched = p_sched
      AND o1.op IN ('r','w') AND o2.op IN ('r','w')
    ORDER BY 1, 2;
$$;

-- ---------------------------------------------------------------------
-- Q3 — Détecter un cycle (WITH RECURSIVE)
-- On autorise le retour au nœud de départ, et seulement lui.
-- Chaque cycle n'est affiché qu'une fois : on le fait partir de sa plus
-- petite transaction (sinon T1->T2->T1 et T2->T1->T2 seraient deux lignes).
-- ---------------------------------------------------------------------
-- Requête seule (valeur fixe 'S0p') :
-- WITH RECURSIVE chemins(depart, courant, trajet) AS (
--     SELECT de, vers, ARRAY[de, vers] FROM graphe('S0p')
--   UNION ALL
--     SELECT c.depart, g.vers, c.trajet || g.vers
--     FROM chemins c JOIN graphe('S0p') g ON g.de = c.courant
--     WHERE c.courant <> c.depart                 -- un cycle trouvé n'est plus prolongé
--       AND (g.vers = c.depart OR NOT g.vers = ANY (c.trajet))   -- anti-boucle
-- )
-- SELECT array_to_string(ARRAY(SELECT 'T' || t FROM unnest(trajet) t), ' -> ') AS cycle
-- FROM chemins
-- WHERE courant = depart AND depart = (SELECT min(t) FROM unnest(trajet) t);

DROP FUNCTION IF EXISTS cycles(text);
CREATE OR REPLACE FUNCTION cycles(p_sched TEXT)
RETURNS TABLE (cycle TEXT)
LANGUAGE sql AS $$
    WITH RECURSIVE g AS (SELECT * FROM graphe(p_sched)),
    chemins(depart, courant, trajet) AS (
        SELECT de, vers, ARRAY[de, vers] FROM g
      UNION ALL
        SELECT c.depart, g.vers, c.trajet || g.vers
        FROM chemins c JOIN g ON g.de = c.courant
        WHERE c.courant <> c.depart
          AND (g.vers = c.depart OR NOT g.vers = ANY (c.trajet))
    )
    SELECT array_to_string(ARRAY(SELECT 'T' || t FROM unnest(trajet) t), ' -> ')
    FROM chemins
    WHERE courant = depart
      AND depart = (SELECT min(t) FROM unnest(trajet) t)
    ORDER BY 1;
$$;

-- ---------------------------------------------------------------------
-- Q4 — Outils complémentaires : ordres en série et critères de reprise
-- ---------------------------------------------------------------------

-- Tous les ordres en série équivalents (tri topologique exhaustif)
DROP FUNCTION IF EXISTS ordres(text);
CREATE OR REPLACE FUNCTION ordres(p_sched TEXT)
RETURNS TABLE (ordre TEXT)
LANGUAGE sql AS $$
    WITH RECURSIVE tx AS (SELECT DISTINCT o.tx FROM ops o WHERE o.sched = p_sched),
    g AS (SELECT * FROM graphe(p_sched)),
    seq(liste) AS (
        SELECT ARRAY[]::INT[]
      UNION ALL
        SELECT s.liste || t.tx
        FROM seq s JOIN tx t ON NOT t.tx = ANY (s.liste)
        -- t peut venir maintenant si tous ses prédécesseurs sont déjà placés
        WHERE NOT EXISTS (SELECT 1 FROM g WHERE g.vers = t.tx
                                          AND NOT g.de = ANY (s.liste || t.tx))
    )
    SELECT array_to_string(ARRAY(SELECT 'T' || x FROM unnest(liste) x), ' ; ')
    FROM seq
    WHERE cardinality(liste) = (SELECT count(*) FROM tx)
      AND NOT EXISTS (SELECT 1 FROM cycles(p_sched))
    ORDER BY 1;
$$;

-- « lit-depuis » : chaque lecture r_j(x) et la dernière écriture de x qui la précède
DROP FUNCTION IF EXISTS lectures_de(text);
CREATE OR REPLACE FUNCTION lectures_de(p_sched TEXT)
RETURNS TABLE (pos_lecture INT, lecteur INT, pos_ecriture INT, ecrivain INT, item TEXT)
LANGUAGE sql AS $$
    SELECT r.pos, r.tx, w.pos, w.tx, r.item
    FROM ops r
    JOIN LATERAL (SELECT w.pos, w.tx FROM ops w
                  WHERE w.sched = r.sched AND w.item = r.item
                    AND w.op = 'w' AND w.pos < r.pos
                  ORDER BY w.pos DESC LIMIT 1) w ON true
    WHERE r.sched = p_sched AND r.op = 'r' AND w.tx <> r.tx;
$$;

-- position de fin (c ou a) d'une transaction ; NULL si non terminée
DROP FUNCTION IF EXISTS fin(text, int);
CREATE OR REPLACE FUNCTION fin(p_sched TEXT, p_tx INT)
RETURNS INT LANGUAGE sql AS $$
    SELECT min(pos) FROM ops WHERE sched = p_sched AND tx = p_tx AND op IN ('c','a');
$$;
DROP FUNCTION IF EXISTS pos_commit(text, int);
CREATE OR REPLACE FUNCTION pos_commit(p_sched TEXT, p_tx INT)
RETURNS INT LANGUAGE sql AS $$
    SELECT min(pos) FROM ops WHERE sched = p_sched AND tx = p_tx AND op = 'c';
$$;

-- Recouvrable : si Tj lit une valeur écrite par Ti et Tj valide, Ti a validé avant Tj
DROP FUNCTION IF EXISTS recouvrable(text);
CREATE OR REPLACE FUNCTION recouvrable(p_sched TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM lectures_de(p_sched) l
    WHERE pos_commit(p_sched, l.lecteur) IS NOT NULL
      AND (pos_commit(p_sched, l.ecrivain) IS NULL
           OR pos_commit(p_sched, l.ecrivain) > pos_commit(p_sched, l.lecteur));
    RETURN NOT FOUND;
END;
$$;

-- Sans cascade : on ne lit que des valeurs déjà validées
DROP FUNCTION IF EXISTS sans_cascade(text);
CREATE OR REPLACE FUNCTION sans_cascade(p_sched TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM lectures_de(p_sched) l
    WHERE pos_commit(p_sched, l.ecrivain) IS NULL
       OR pos_commit(p_sched, l.ecrivain) > l.pos_lecture;
    RETURN NOT FOUND;
END;
$$;

-- Strict : ni lecture ni écriture d'une donnée écrite par une transaction non terminée
DROP FUNCTION IF EXISTS strict(text);
CREATE OR REPLACE FUNCTION strict(p_sched TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1
    FROM ops w JOIN ops o ON o.sched = w.sched AND o.item = w.item
                         AND o.pos > w.pos AND o.tx <> w.tx AND o.op IN ('r','w')
    WHERE w.sched = p_sched AND w.op = 'w'
      AND (fin(p_sched, w.tx) IS NULL OR fin(p_sched, w.tx) > o.pos);
    RETURN NOT FOUND;
END;
$$;

-- Bilan d'un ordonnancement (une ligne)
DROP FUNCTION IF EXISTS bilan(text);
CREATE OR REPLACE FUNCTION bilan(p_sched TEXT)
RETURNS TABLE (ordonnancement TEXT, arcs TEXT, cycle TEXT, serialisable BOOLEAN,
               ordre_en_serie TEXT, recouvrable BOOLEAN, sans_cascade BOOLEAN, strict BOOLEAN)
LANGUAGE sql AS $$
    SELECT p_sched,
           (SELECT string_agg('T' || de || '->T' || vers, ', ' ORDER BY de, vers) FROM graphe(p_sched)),
           (SELECT string_agg(c.cycle, ' | ') FROM cycles(p_sched) c),
           NOT EXISTS (SELECT 1 FROM cycles(p_sched)),
           (SELECT string_agg(o.ordre, ' | ') FROM ordres(p_sched) o),
           recouvrable(p_sched), sans_cascade(p_sched), strict(p_sched);
$$;

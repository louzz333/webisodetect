-- ============================================================
-- Projet : WebIsoDetect
-- Responsable : M1 - PostgreSQL et experiences de concurrence
-- Fichier : reset_recherche.sql
-- Objectif : restaurer l'etat initial avant chaque experience.
-- ============================================================

-- PREREQUIS :
-- La table recherche.gardes doit deja exister.
--
-- Toutes les transactions de l'experience precedente
-- doivent etre terminees avant la reinitialisation.

-- Ouvrir une transaction explicite.
--
-- DELETE et INSERT doivent appartenir a la meme transaction
-- pour garantir l'atomicite de la reinitialisation.
BEGIN;

-- Supprimer toutes les lignes de notre table experimentale.
--
-- L'absence de clause WHERE est volontaire.
-- Nous souhaitons restaurer exactement notre jeu de donnees.
--
-- DELETE conserve la structure de la table, ses contraintes
-- et ses index.
DELETE FROM recherche.gardes;

-- Recreer les deux medecins avec leur etat initial.
--
-- Les deux medecins sont de garde avant chaque experience.
-- PostgreSQL cree de nouvelles versions de lignes,
-- identifiables notamment grace a la colonne systeme xmin.
INSERT INTO recherche.gardes (nom, de_garde)
VALUES
    ('Alami', TRUE),
    ('Bennani', TRUE);

-- Valider ensemble la suppression et les insertions.
--
-- Les nouvelles donnees deviennent visibles pour les
-- transactions dont l'instantane permet de les observer.
COMMIT;

-- Afficher les lignes obtenues apres la reinitialisation.
--
-- ORDER BY nom garantit un ordre d'affichage stable.
SELECT nom, de_garde
FROM recherche.gardes
ORDER BY nom;

-- Calculer les indicateurs permettant de verifier
-- les conditions initiales du protocole.
SELECT

    -- Nombre total de medecins presents dans la table.
    COUNT(*) AS nb_medecins,

    -- FILTER limite le comptage aux medecins de garde.
    -- Seules les lignes satisfaisant WHERE de_garde
    -- sont prises en compte dans ce compteur.
    COUNT(*) FILTER (WHERE de_garde) AS nb_de_garde,

    -- Evaluer l'invariant metier.
    -- Le resultat est un booleen : TRUE ou FALSE.
    COUNT(*) FILTER (WHERE de_garde) >= 1 AS invariant_respecte

FROM recherche.gardes;

-- ============================================================
-- RESULTAT ATTENDU
-- ============================================================
--
-- nom      | de_garde
-- ---------+---------
-- Alami    | t
-- Bennani  | t
--
-- nb_medecins | nb_de_garde | invariant_respecte
-- ------------+-------------+-------------------
--      2      |      2      |         t
--
-- Les SELECT finaux permettent de controler le reset.
-- Ils n'imposent pas automatiquement ces valeurs :
-- ils affichent les resultats pour verification.
-- ============================================================
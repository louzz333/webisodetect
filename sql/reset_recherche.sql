-- ============================================================
-- Projet : WebIsoDetect
-- Responsable : M1 - PostgreSQL et experiences de concurrence
-- Fichier : reset_recherche.sql
-- Objectif : restaurer l'etat initial avant chaque experience.
-- ============================================================

-- Ce script doit etre execute lorsque toutes les transactions
-- de l'experience precedente sont terminees.

-- Commencer une transaction pour rendre le reset atomique.
BEGIN;

-- Supprimer uniquement les donnees experimentales
-- de notre table gardes, sans modifier sa structure.
DELETE FROM recherche.gardes;

-- Restaurer exactement les deux medecins de notre scenario.
-- Les deux medecins doivent initialement etre de garde.
INSERT INTO recherche.gardes (nom, de_garde)
VALUES
    ('Alami', TRUE),
    ('Bennani', TRUE);

-- Valider la reinitialisation.
COMMIT;

-- Afficher l'etat obtenu apres le reset.
SELECT nom, de_garde
FROM recherche.gardes
ORDER BY nom;

-- Verifier le nombre de medecins et notre invariant metier.
SELECT
    COUNT(*) AS nb_medecins,
    COUNT(*) FILTER (WHERE de_garde) AS nb_de_garde,
    COUNT(*) FILTER (WHERE de_garde) >= 1 AS invariant_respecte
FROM recherche.gardes;

--Pourquoi placer DELETE et INSERT dans une même transaction?
--Le regroupement des opérations garantit l'atomicité de la réinitialisation.

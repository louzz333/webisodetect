-- ============================================================
-- Projet : WebIsoDetect
-- Responsable : M1 - PostgreSQL et experiences de concurrence
-- Fichier : 00_recherche.sql
-- Objectif : initialiser les structures de la base du projet.
-- ============================================================

-- Ouvrir une transaction explicite.
-- Les operations sont validees ensemble par le COMMIT final.
-- En cas d'erreur SQL avant la validation, la transaction
-- peut etre annulee sans conserver une initialisation partielle.
BEGIN;

-- Creer un espace de noms reserve aux tables experimentales.
-- Cela permet de distinguer nos tables de celles du professeur
-- presentes dans le schema public.
--
-- IF NOT EXISTS evite une erreur si le schema existe deja.
CREATE SCHEMA IF NOT EXISTS recherche;

-- Creer la table utilisee dans les experiences A, B, C et D.
--
-- IF NOT EXISTS permet de relancer le script sans recreer
-- une table deja presente.
-- Attention : cette instruction ne verifie pas que la
-- structure d'une table existante est conforme.
CREATE TABLE IF NOT EXISTS recherche.gardes (

    -- TEXT permet de stocker le nom du medecin.
    --
    -- PRIMARY KEY garantit l'unicite du nom et interdit NULL.
    -- PostgreSQL cree egalement un index unique pour cette cle.
    nom TEXT PRIMARY KEY,

    -- BOOLEAN represente l'etat de garde du medecin.
    -- TRUE  : le medecin est de garde.
    -- FALSE : le medecin n'est pas de garde.
    --
    -- NOT NULL interdit un etat indetermine.
    de_garde BOOLEAN NOT NULL

);

-- Inserer les deux medecins du protocole experimental.
-- Les deux sont initialement de garde.
INSERT INTO recherche.gardes (nom, de_garde)
VALUES
    ('Alami', TRUE),
    ('Bennani', TRUE)

-- En cas de conflit sur la cle primaire nom,
-- conserver la ligne existante sans la modifier.
--
-- Cela permet de relancer le script sans inserer de doublons.
-- Attention : cette instruction ne reinitialise pas
-- l'etat des medecins deja presents.
ON CONFLICT (nom) DO NOTHING;

-- Valider les operations de la transaction.
COMMIT;

-- ============================================================
-- REMARQUES IMPORTANTES
-- ============================================================
--
-- Ce script est un script d'initialisation idempotent.
-- Il ne remplace pas reset_recherche.sql.
--
-- L'invariant metier impose qu'au moins un medecin
-- reste de garde.
--
-- Cet invariant interligne n'est volontairement pas impose
-- par une contrainte SQL dans cette table.
--
-- Cela permet d'observer sa violation pendant les experiences
-- de Write Skew et d'etudier l'effet des niveaux d'isolation.
-- ============================================================
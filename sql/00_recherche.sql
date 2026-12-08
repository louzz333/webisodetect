-- ============================================================
-- Projet : WebIsoDetect
-- Responsable : M1 - PostgreSQL et experiences de concurrence
-- Fichier : 00_recherche.sql
-- Objectif : initialiser les structures de la base du projet.
-- ============================================================

-- Regrouper les operations dans une seule transaction.
BEGIN;

-- Ce schema separe nos tables des tables du professeur.
CREATE SCHEMA IF NOT EXISTS recherche;

-- Creer la table partagee des medecins de garde.
CREATE TABLE IF NOT EXISTS recherche.gardes (

    -- Le nom identifie chaque medecin de maniere unique.
    nom TEXT PRIMARY KEY,

    -- TRUE : le medecin est de garde.
    -- FALSE : le medecin n'est pas de garde.
    -- NOT NULL interdit un etat indetermine.
    de_garde BOOLEAN NOT NULL

);

-- Inserer les deux medecins dans leur etat initial.
INSERT INTO recherche.gardes (nom, de_garde)
VALUES
    ('Alami', TRUE),
    ('Bennani', TRUE)

-- Ne pas inserer de doublons si le script est relance.
ON CONFLICT (nom) DO NOTHING;

-- Valider la creation des structures et les insertions.
COMMIT;
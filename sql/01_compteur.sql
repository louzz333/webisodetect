-- sql/01_compteur.sql
-- Correction (2) du Write Skew (Membre 5) : contrainte multi-lignes via table compteur.
-- Un CHECK simple sur recherche.gardes ne voit qu'une ligne à la fois et ne peut pas
-- vérifier l'invariant global « au moins un médecin de garde ».
-- Cette table compteur + trigger maintient le nombre de médecins de garde et
-- interdit de descendre sous 1 (SQLSTATE 23514 : check_violation).

CREATE SCHEMA IF NOT EXISTS recherche;

CREATE TABLE IF NOT EXISTS recherche.garde_compteur (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    nb_de_garde INTEGER NOT NULL CHECK (nb_de_garde >= 1)
);

-- Synchronisation initiale du compteur à partir de recherche.gardes
INSERT INTO recherche.garde_compteur (id, nb_de_garde)
VALUES (1, GREATEST(1, (SELECT count(*)::integer FROM recherche.gardes WHERE de_garde)))
ON CONFLICT (id) DO UPDATE
SET nb_de_garde = GREATEST(1, (SELECT count(*)::integer FROM recherche.gardes WHERE de_garde));

CREATE OR REPLACE FUNCTION recherche.maj_garde_compteur()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    delta INTEGER := 0;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.de_garde THEN
            delta := 1;
        END IF;
    ELSIF TG_OP = 'DELETE' THEN
        IF OLD.de_garde THEN
            delta := -1;
        END IF;
    ELSIF TG_OP = 'UPDATE' THEN
        IF OLD.de_garde IS DISTINCT FROM NEW.de_garde THEN
            delta := CASE WHEN NEW.de_garde THEN 1 ELSE -1 END;
        END IF;
    END IF;

    IF delta <> 0 THEN
        UPDATE recherche.garde_compteur
        SET nb_de_garde = nb_de_garde + delta
        WHERE id = 1;
    END IF;

    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_maj_garde_compteur ON recherche.gardes;
CREATE TRIGGER trg_maj_garde_compteur
AFTER INSERT OR UPDATE OR DELETE ON recherche.gardes
FOR EACH ROW
EXECUTE FUNCTION recherche.maj_garde_compteur();

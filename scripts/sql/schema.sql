-- Schéma relationnel de QueenBee (PostgreSQL). Exécuté par l'API de chargement, idempotent.
-- Source de vérité : utilisateurs, sites, coopératives, ruches (référence) et récoltes.

CREATE TABLE IF NOT EXISTS pays (
    code      CHAR(2) PRIMARY KEY,
    nom       TEXT NOT NULL,
    indicatif TEXT NOT NULL,
    devise    CHAR(3) NOT NULL
);

CREATE TABLE IF NOT EXISTS sites (
    code      TEXT PRIMARY KEY,
    nom       TEXT NOT NULL,
    pays      CHAR(2) NOT NULL REFERENCES pays(code),
    latitude  DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180)
);

CREATE TABLE IF NOT EXISTS cooperatives (
    id        INTEGER PRIMARY KEY,
    nom       TEXT NOT NULL UNIQUE,
    site_code TEXT NOT NULL REFERENCES sites(code),
    cree_le   DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS utilisateurs (
    code                 TEXT PRIMARY KEY CHECK (code ~ '^US-[0-9]{4}$'),
    nom                  TEXT NOT NULL,
    prenom               TEXT NOT NULL,
    email                TEXT NOT NULL UNIQUE,
    telephone            TEXT NOT NULL,
    role                 TEXT NOT NULL CHECK (role IN ('apiculteur','coordinateur','gestionnaire','administrateur')),
    cooperative_id       INTEGER REFERENCES cooperatives(id),
    site_code            TEXT REFERENCES sites(code),
    pays                 CHAR(2) NOT NULL REFERENCES pays(code),
    actif                BOOLEAN NOT NULL DEFAULT TRUE,
    consentement_donnees BOOLEAN NOT NULL,
    consentement_le      DATE,
    cree_le              TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS ruches (
    code           TEXT PRIMARY KEY CHECK (code ~ '^RU-[0-9]{4}$'),
    site_code      TEXT NOT NULL REFERENCES sites(code),
    cooperative_id INTEGER NOT NULL REFERENCES cooperatives(id),
    apiculteur     TEXT NOT NULL REFERENCES utilisateurs(code),
    espece         TEXT NOT NULL,
    type_ruche     TEXT NOT NULL CHECK (type_ruche IN ('traditionnelle','kenyane','langstroth')),
    actif          BOOLEAN NOT NULL,
    latitude       DOUBLE PRECISION NOT NULL,
    longitude      DOUBLE PRECISION NOT NULL,
    installee_le   DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS recoltes (
    id             INTEGER PRIMARY KEY,
    ruche_code     TEXT NOT NULL REFERENCES ruches(code),
    cooperative_id INTEGER NOT NULL REFERENCES cooperatives(id),
    date_recolte   DATE NOT NULL,
    quantite_kg    NUMERIC(6,2) NOT NULL CHECK (quantite_kg > 0),
    type_miel      TEXT NOT NULL CHECK (type_miel IN ('toutes_fleurs','mangrove','anacarde')),
    humidite_pct   NUMERIC(4,1) NOT NULL,
    prix_fcfa_kg   INTEGER NOT NULL CHECK (prix_fcfa_kg > 0),
    devise         CHAR(3) NOT NULL CHECK (devise IN ('XOF','XAF'))
);

CREATE INDEX IF NOT EXISTS recoltes_ruche_idx ON recoltes(ruche_code);
CREATE INDEX IF NOT EXISTS ruches_site_idx ON ruches(site_code);

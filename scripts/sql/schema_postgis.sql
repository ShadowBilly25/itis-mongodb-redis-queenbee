-- Partie géospatiale, appliquée seulement si l'extension PostGIS est disponible
-- (image postgis/postgis). Sinon l'API de chargement l'ignore et le signale.

CREATE EXTENSION IF NOT EXISTS postgis;

ALTER TABLE sites  ADD COLUMN IF NOT EXISTS position geography(Point, 4326);
ALTER TABLE ruches ADD COLUMN IF NOT EXISTS position geography(Point, 4326);

UPDATE sites  SET position = ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography;
UPDATE ruches SET position = ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography;

CREATE INDEX IF NOT EXISTS ruches_position_gix ON ruches USING GIST (position);

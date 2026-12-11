-- Run as the postgres superuser:  psql -U postgres -f scripts/sql/create_db.sql
-- Replace CHANGE_ME with the password you put in .env (SIG_DATABASE_URL).
CREATE ROLE sig LOGIN PASSWORD 'CHANGE_ME';
CREATE DATABASE sig_invest OWNER sig;
\connect sig_invest
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
GRANT ALL ON SCHEMA public TO sig;
-- Lets migrations register EPSG:9377 if this PostGIS build lacks it.
GRANT SELECT, INSERT ON spatial_ref_sys TO sig;

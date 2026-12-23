-- Postgres runs this once, when the pgdata volume is empty; `make infra-reset` runs it again.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

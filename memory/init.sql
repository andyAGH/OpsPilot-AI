CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE incident_history (
    id text PRIMARY KEY,
    symptoms text NOT NULL,
    hypothesis text NOT NULL,
    next_check text NOT NULL,
    embedding vector(256) NOT NULL
);
\getenv reader_password READER_PASSWORD
CREATE ROLE history_reader LOGIN PASSWORD :'reader_password';
GRANT SELECT ON incident_history TO history_reader;
ALTER ROLE history_reader SET default_transaction_read_only = on;

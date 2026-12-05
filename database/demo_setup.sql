\set ON_ERROR_STOP on
\getenv demo_password DEMO_PASSWORD
BEGIN;
SELECT pg_advisory_xact_lock(19051991);

CREATE TABLE IF NOT EXISTS users (
    id              SERIAL PRIMARY KEY,
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL DEFAULT 'member',
    created_at      TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE EXTENSION IF NOT EXISTS pgcrypto;
SELECT NOT EXISTS (SELECT 1 FROM users WHERE email = 'demo@finpilot.test') AS create_demo \gset
\if :create_demo
    INSERT INTO organizations (name) VALUES ('FinPilot Demo') RETURNING id AS demo_org_id \gset
    INSERT INTO users (email, password_hash, organization_id, role)
    VALUES ('demo@finpilot.test', crypt(:'demo_password', gen_salt('bf', 10)), :demo_org_id, 'member');

    CREATE TEMP TABLE demo_transactions (
        date DATE, amount NUMERIC(12, 2), type TEXT, category TEXT, description TEXT
    ) ON COMMIT DROP;
    \copy demo_transactions FROM '/demo/seed_transactions.csv' WITH (FORMAT csv, HEADER true)
    INSERT INTO transactions (org_id, date, amount, type, category, description)
    SELECT :demo_org_id, date, amount, type, category, description FROM demo_transactions;
\else
    UPDATE users AS u
    SET password_hash = crypt(:'demo_password', gen_salt('bf', 10))
    FROM organizations AS o
    WHERE u.organization_id = o.id AND o.name = 'FinPilot Demo'
      AND u.email = 'demo@finpilot.test' AND u.role = 'member'
      AND u.password_hash <> crypt(:'demo_password', u.password_hash);
\endif
COMMIT;

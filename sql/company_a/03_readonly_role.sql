-- Phase 5: Create a non-superuser read-only role for safe query execution.
-- Run as an admin user against company_a_db (replace password placeholder before running manually):
--   psql -U postgres -d company_a_db -f sql/company_a/03_readonly_role.sql

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'copilot_readonly') THEN
        CREATE ROLE copilot_readonly WITH
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            PASSWORD 'CHANGE_ME_READONLY_PASSWORD';
    END IF;
END $$;

GRANT CONNECT ON DATABASE company_a_db TO copilot_readonly;
GRANT USAGE ON SCHEMA public TO copilot_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO copilot_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO copilot_readonly;

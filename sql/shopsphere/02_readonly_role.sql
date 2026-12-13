-- Grant read-only SELECT access on shopsphere_db to copilot_readonly (non-superuser).
-- Run as an admin user against shopsphere_db:
--   psql -U postgres -d shopsphere_db -f sql/shopsphere/02_readonly_role.sql

GRANT CONNECT ON DATABASE shopsphere_db TO copilot_readonly;
GRANT USAGE ON SCHEMA public TO copilot_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO copilot_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO copilot_readonly;

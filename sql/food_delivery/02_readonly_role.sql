-- Grant read-only SELECT access on food_delivery_db to copilot_readonly.
GRANT CONNECT ON DATABASE food_delivery_db TO copilot_readonly;
GRANT USAGE ON SCHEMA public TO copilot_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO copilot_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO copilot_readonly;

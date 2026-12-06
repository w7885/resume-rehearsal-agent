CREATE TABLE execution_owner (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    epoch BIGINT NOT NULL CHECK (epoch > 0),
    owner_id TEXT NOT NULL CHECK (length(owner_id) = 32),
    backend_pid INTEGER NOT NULL CHECK (backend_pid > 0)
);
ALTER TABLE execution_owner ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON execution_owner FROM PUBLIC;
-- Application ownership is private and must not become a Data API surface.
DO $$
DECLARE role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE format('REVOKE ALL ON execution_owner FROM %I', role_name);
        END IF;
    END LOOP;
END $$;
